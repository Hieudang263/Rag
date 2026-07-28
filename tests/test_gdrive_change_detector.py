"""
Unit tests for GDriveChangeDetector self-healing logic and reset_seen_state
"""

from unittest.mock import MagicMock

from app.services.gdrive_change_detector import GDriveChangeDetector


def test_gdrive_change_detector_self_healing_empty_qdrant(mocker):
    mocker.patch("app.services.gdrive_change_detector.get_redis_client")

    detector = GDriveChangeDetector(folder_id="fake_folder")
    detector.qdrant = MagicMock()
    detector.qdrant.get_all_sources.return_value = (
        set()
    )  # Qdrant empty (e.g. after make reindex)

    mocker.patch.object(
        detector,
        "_list_remote",
        return_value={"file1.pdf": "md5_hash_1", "file2.pdf": "md5_hash_2"},
    )
    detector.redis.hgetall.return_value = {
        b"file1.pdf": b"md5_hash_1",
        b"file2.pdf": b"md5_hash_2",
    }
    detector.redis.exists.return_value = False

    mocker.patch(
        "app.services.gdrive_change_detector.job_store.has_running_jobs",
        return_value=False,
    )

    changed, removed = detector.compute_changes()

    # Even though seen.get(rel) == key, because Qdrant is empty (0 vectors),
    # self-healing must trigger and mark both files as changed!
    assert len(changed) == 2
    changed_paths = [c.rel_path for c in changed]
    assert "file1.pdf" in changed_paths
    assert "file2.pdf" in changed_paths


def test_gdrive_change_detector_reset_seen_state(mocker):
    mocker.patch("app.services.gdrive_change_detector.get_redis_client")

    detector = GDriveChangeDetector(folder_id="fake_folder")
    detector.redis.exists.return_value = True
    detector.redis.scan_iter.return_value = [b"gdrive:in_flight:file1.pdf"]

    deleted = detector.reset_seen_state()
    assert deleted == 2
    detector.redis.delete.assert_any_call("gdrive:seen")
    detector.redis.delete.assert_any_call(b"gdrive:in_flight:file1.pdf")
