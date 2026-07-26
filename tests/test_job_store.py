from unittest.mock import patch

import fakeredis
import pytest

from app.core.job_store import JobStore


@pytest.fixture
def fake_redis_client():
    return fakeredis.FakeRedis(decode_responses=False)


@pytest.fixture
def job_store(fake_redis_client):
    # Patch get_redis_client in job_store to return fake_redis_client
    with patch("app.core.job_store.get_redis_client", return_value=fake_redis_client):
        store = JobStore()

        def mock_state_transition(keys, args):
            job_key = keys[0]
            target_status, timestamp = args[0], args[1]
            current_status = fake_redis_client.hget(job_key, "status")
            if not current_status:
                return 0
            if isinstance(current_status, bytes):
                current_status = current_status.decode("utf-8")

            valid = False
            if current_status == "queued" and target_status in ("running", "failed"):
                valid = True
            elif current_status == "running" and target_status in (
                "succeeded",
                "failed",
            ):
                valid = True

            if valid:
                fake_redis_client.hset(job_key, "status", target_status)
                if target_status == "running":
                    fake_redis_client.hset(job_key, "started_at", timestamp)
                else:
                    fake_redis_client.hset(job_key, "finished_at", timestamp)
                return 1
            return 0

        def mock_release_lock(keys, args):
            job_key = keys[0]
            job_id = args[0]
            current = fake_redis_client.get(job_key)
            if current:
                if isinstance(current, bytes):
                    current = current.decode("utf-8")
                if current == job_id:
                    fake_redis_client.delete(job_key)
                    return 1
            return 0

        store._state_transition_script = mock_state_transition
        store._release_lock_script = mock_release_lock

        yield store


def test_create_and_get_job(job_store):
    job_id = "test-job-1"
    job_store.create_job(job_id, retry_of="old-job")

    job = job_store.get_job(job_id)
    assert job is not None
    assert job["job_id"] == job_id
    assert job["status"] == "queued"
    assert job["retry_of"] == "old-job"
    assert job["docs_total"] == 0
    assert job["duration_seconds"] == 0.0

    # Ensure get_job returns None for non-existent job
    assert job_store.get_job("missing-job") is None


def test_update_job_status_valid_transitions(job_store):
    job_id = "test-transition"
    job_store.create_job(job_id)

    # QUEUED -> RUNNING
    success = job_store.update_job_status(job_id, "running")
    assert success is True
    job = job_store.get_job(job_id)
    assert job["status"] == "running"
    assert job["started_at"] != ""

    # RUNNING -> SUCCEEDED
    success = job_store.update_job_status(job_id, "succeeded")
    assert success is True
    job = job_store.get_job(job_id)
    assert job["status"] == "succeeded"
    assert job["finished_at"] != ""
    assert job["duration_seconds"] >= 0.0


def test_update_job_status_invalid_transitions(job_store):
    job_id = "test-invalid-transition"
    job_store.create_job(job_id)

    # QUEUED -> SUCCEEDED (Not allowed)
    success = job_store.update_job_status(job_id, "succeeded")
    assert success is False
    assert job_store.get_job(job_id)["status"] == "queued"

    # Move to RUNNING then FAILED
    job_store.update_job_status(job_id, "running")
    job_store.update_job_status(job_id, "failed")

    # FAILED -> RUNNING (Not allowed)
    success = job_store.update_job_status(job_id, "running")
    assert success is False


def test_finalize_job(job_store):
    job_id = "test-finalize"
    job_store.create_job(job_id)
    job_store.update_job_status(job_id, "running")

    # Finalize with metrics
    job_store.finalize_job(
        job_id,
        status="succeeded",
        docs_processed=5,
        docs_failed=1,
        docs_skipped=2,
        docs_updated=3,
    )

    job = job_store.get_job(job_id)
    assert job["status"] == "succeeded"
    assert job["docs_processed"] == 5
    assert job["docs_failed"] == 1
    assert job["docs_skipped"] == 2
    assert job["docs_updated"] == 3


def test_folder_lock(job_store):
    folder_path = "/data/inbox"
    job_id = "lock-job-1"

    # Acquire lock
    assert job_store.acquire_folder_lock(folder_path, job_id) is True

    # Try acquiring again (should fail)
    assert job_store.acquire_folder_lock(folder_path, "lock-job-2") is False

    # Release lock
    assert job_store.release_folder_lock(folder_path, job_id) is True

    # Can acquire again after release
    assert job_store.acquire_folder_lock(folder_path, "lock-job-3") is True


def test_list_jobs(job_store):
    job_store.create_job("job-1")
    job_store.create_job("job-2")

    jobs = job_store.list_jobs()
    assert len(jobs) == 2
    ids = {j["job_id"] for j in jobs}
    assert ids == {"job-1", "job-2"}


# ── Streaming per-file: increment_and_maybe_finalize (thay chord finalize) ──


def test_increment_auto_finalizes_succeeded(job_store):
    job_store.create_job("j1")
    job_store.acquire_folder_lock("/folder", "j1")
    job_store.set_docs_total("j1", 2)
    job_store.update_job_status("j1", "running")

    # 1/2 file xong → vẫn running.
    job_store.increment_and_maybe_finalize("j1", "processed", "/folder")
    assert job_store.get_job("j1")["status"] == "running"

    # 2/2 → tự finalize succeeded (không có failed).
    job_store.increment_and_maybe_finalize("j1", "updated", "/folder")
    job = job_store.get_job("j1")
    assert job["status"] == "succeeded"
    assert job["docs_processed"] == 1
    assert job["docs_updated"] == 1


def test_increment_auto_finalizes_failed_when_any_failed(job_store):
    job_store.create_job("j2")
    job_store.set_docs_total("j2", 2)
    job_store.update_job_status("j2", "running")

    job_store.increment_and_maybe_finalize("j2", "processed")
    job_store.increment_and_maybe_finalize("j2", "failed")

    job = job_store.get_job("j2")
    assert job["status"] == "failed"
    assert job["docs_failed"] == 1
    assert job["docs_processed"] == 1


def test_increment_no_finalize_before_running(job_store):
    # Chưa chuyển running → dù đủ docs_total cũng không finalize (guard status).
    job_store.create_job("j3")
    job_store.set_docs_total("j3", 1)
    job_store.increment_and_maybe_finalize("j3", "processed")
    assert job_store.get_job("j3")["status"] == "queued"


def test_set_and_get_file_status(job_store):
    job_store.set_file_status("j10", "book1.pdf", "processing")
    job_store.set_file_status("j10", "book2.docx", "processed")
    files_map = job_store.get_job_files("j10")
    assert files_map == {"book1.pdf": "processing", "book2.docx": "processed"}

    # empty when job_id doesn't exist
    assert job_store.get_job_files("non_existent") == {}
