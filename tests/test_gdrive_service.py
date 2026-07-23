"""
Unit tests for GoogleDriveSyncService (Rclone based)
"""

from unittest.mock import MagicMock

from app.services.gdrive_service import GoogleDriveSyncService


def test_gdrive_sync_folder_missing_folder_id(mocker):
    mocker.patch(
        "app.services.gdrive_service.settings",
        gdrive_folder_id="",
        ingest_folder="/tmp",
    )
    service = GoogleDriveSyncService()
    res = service.sync_folder("", "/tmp/test_dir")
    assert res["status"] == "error"
    assert "folder_id" in res["message"].lower()


def test_gdrive_sync_folder_rclone_success(mocker, tmp_path):
    service = GoogleDriveSyncService()

    # Mock subprocess.run for rclone sync
    mock_run = mocker.patch("subprocess.run")
    mock_run.return_value = MagicMock(returncode=0, stderr="")

    gdrive_dir = tmp_path / "gdrive"
    gdrive_dir.mkdir(parents=True, exist_ok=True)
    test_file = gdrive_dir / "test.pdf"
    test_file.write_text("sample content")

    res = service.sync_folder("fake_folder_123", str(tmp_path))
    assert res["status"] == "success"
    mock_run.assert_called_once()


def test_gdrive_reconcile_deletions(mocker, tmp_path):
    service = GoogleDriveSyncService()

    gdrive_dir = tmp_path / "gdrive"
    gdrive_dir.mkdir(parents=True, exist_ok=True)
    deleted_local_file = gdrive_dir / "old_doc.pdf"
    deleted_local_file.write_text("dummy content")

    mock_qdrant_cls = mocker.patch("app.clients.qdrant_client.QdrantClient")
    mock_qdrant = mock_qdrant_cls.return_value

    def side_effect_subprocess(*args, **kwargs):
        # Simulate rclone deleting the local file during sync
        if deleted_local_file.exists():
            deleted_local_file.unlink()
        return MagicMock(returncode=0, stderr="")

    mocker.patch("subprocess.run", side_effect=side_effect_subprocess)

    res = service.sync_folder("fake_folder_123", str(tmp_path))

    assert res["status"] == "success"
    assert res["deleted"] == 1
    assert not deleted_local_file.exists()
    assert mock_qdrant.delete_by_source.called
