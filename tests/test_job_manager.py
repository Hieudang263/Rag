import fakeredis
import pytest

from app.schemas.job import JobStatus
from app.services.job_manager import InvalidTransitionError, JobManager


@pytest.fixture
def fake_redis_client():
    """Provides a fakeredis client for testing."""
    return fakeredis.FakeRedis(decode_responses=True)


@pytest.fixture
def job_manager(fake_redis_client):
    """Provides a JobManager instance configured with fakeredis."""
    return JobManager(redis_client=fake_redis_client)


def test_create_and_get_job(job_manager):
    job_id = "test-job-1"
    job = job_manager.create_job(job_id)

    assert job.id == job_id
    assert job.status == JobStatus.QUEUED
    assert job.result is None
    assert job.error is None

    # Test retrieval
    fetched_job = job_manager.get_job(job_id)
    assert fetched_job.id == job.id
    assert fetched_job.status == job.status

    # Test duplicate creation
    with pytest.raises(ValueError):
        job_manager.create_job(job_id)


def test_list_jobs(job_manager):
    job_manager.create_job("job-1")
    job_manager.create_job("job-2")

    jobs = job_manager.list_jobs()
    assert len(jobs) == 2
    assert {j.id for j in jobs} == {"job-1", "job-2"}


def test_valid_state_transitions(job_manager):
    job_id = "test-transition"
    job_manager.create_job(job_id)

    # QUEUED -> RUNNING
    job = job_manager.update_status(job_id, JobStatus.RUNNING)
    assert job.status == JobStatus.RUNNING

    # RUNNING -> SUCCEEDED
    job = job_manager.update_status(
        job_id, JobStatus.SUCCEEDED, result={"files_processed": 5}
    )
    assert job.status == JobStatus.SUCCEEDED
    assert job.result == {"files_processed": 5}


def test_invalid_one_way_transition_from_succeeded(job_manager):
    job_id = "test-succeeded"
    job_manager.create_job(job_id)
    job_manager.update_status(job_id, JobStatus.RUNNING)
    job_manager.update_status(job_id, JobStatus.SUCCEEDED)

    # Attempt to go backwards SUCCEEDED -> RUNNING
    with pytest.raises(InvalidTransitionError) as exc_info:
        job_manager.update_status(job_id, JobStatus.RUNNING)
    assert "Cannot transition job" in str(exc_info.value)

    # Attempt to go backwards SUCCEEDED -> QUEUED
    with pytest.raises(InvalidTransitionError):
        job_manager.update_status(job_id, JobStatus.QUEUED)


def test_invalid_jump_transition_queued_to_succeeded(job_manager):
    job_id = "test-jump"
    job_manager.create_job(job_id)

    # Attempt to jump QUEUED -> SUCCEEDED (Not allowed based on current rules)
    with pytest.raises(InvalidTransitionError):
        job_manager.update_status(job_id, JobStatus.SUCCEEDED)


def test_invalid_one_way_transition_from_failed(job_manager):
    job_id = "test-failed"
    job_manager.create_job(job_id)
    job_manager.update_status(job_id, JobStatus.RUNNING)
    job_manager.update_status(job_id, JobStatus.FAILED, error="Some crash")

    # Attempt to restart a FAILED job directly (Not allowed)
    with pytest.raises(InvalidTransitionError):
        job_manager.update_status(job_id, JobStatus.RUNNING)
