"""
Unit tests for GoogleDriveSyncService
"""

from unittest.mock import MagicMock

from app.services.gdrive_service import GoogleDriveSyncService


def test_gdrive_credentials_load_file_missing(mocker):
    mocker.patch(
        "google.oauth2.service_account.Credentials.from_service_account_file",
        side_effect=FileNotFoundError,
    )
    service = GoogleDriveSyncService()
    assert service.creds is None
    assert service.service is None


def test_gdrive_sync_folder_missing_creds(mocker):
    service = GoogleDriveSyncService()
    service.service = None
    res = service.sync_folder("test_folder_id", "/tmp/test_dir")
    assert res["status"] == "error"
    assert "credentials" in res["message"].lower()


def test_gdrive_sync_folder_missing_folder_id(mocker):
    mocker.patch(
        "app.services.gdrive_service.settings",
        gdrive_folder_id="",
        ingest_folder="/tmp",
        gdrive_credentials_path="non_existent.json",
        gdrive_service_account_json=None,
    )
    service = GoogleDriveSyncService()
    service.service = MagicMock()
    res = service.sync_folder("", "/tmp/test_dir")
    assert res["status"] == "error"
    assert "folder_id" in res["message"].lower()


def test_gdrive_sync_recursive_mock(mocker, tmp_path):
    service = GoogleDriveSyncService()
    mock_files = MagicMock()

    # Mock list files response
    mock_files.list().execute.return_value = {
        "files": [
            {
                "id": "file_1",
                "name": "test_doc.pdf",
                "mimeType": "application/pdf",
            }
        ]
    }

    service.service = MagicMock()
    service.service.files.return_value = mock_files

    # Mock download file
    mocker.patch.object(
        service,
        "_download_file",
        return_value=(tmp_path / "test_doc.pdf", "downloaded"),
    )

    res = service.sync_folder("fake_folder_123", str(tmp_path))
    assert res["status"] == "success"
    assert res["downloaded"] == 1
    assert res["deleted"] == 0


def test_gdrive_reconcile_deletions(mocker, tmp_path):
    service = GoogleDriveSyncService()
    mock_files = MagicMock()

    # Drive has NO files active
    mock_files.list().execute.return_value = {"files": []}

    service.service = MagicMock()
    service.service.files.return_value = mock_files

    # Create a local file in tmp_path/gdrive that was previously synced but deleted on Drive
    gdrive_dir = tmp_path / "gdrive"
    gdrive_dir.mkdir(parents=True, exist_ok=True)
    deleted_local_file = gdrive_dir / "old_doc.pdf"
    deleted_local_file.write_text("dummy content")

    mock_qdrant_cls = mocker.patch("app.clients.qdrant_client.QdrantClient")
    mock_qdrant = mock_qdrant_cls.return_value

    res = service.sync_folder("fake_folder_123", str(tmp_path))

    assert res["status"] == "success"
    assert res["deleted"] == 1
    assert not deleted_local_file.exists()
    mock_qdrant.delete_by_source.assert_called_once_with(str(deleted_local_file))
