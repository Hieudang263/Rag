from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


@patch("app.clients.qdrant_client.QdrantClient")
def test_delete_inbox_file_missing_password(mock_qdrant, client):
    """Calling DELETE /ingest/files without password must return 401."""
    response = client.delete("/ingest/files?source=manual/test.pdf")
    assert response.status_code == 401
    assert "Mật khẩu" in response.json()["detail"]


@patch("app.clients.qdrant_client.QdrantClient")
def test_delete_inbox_file_wrong_password(mock_qdrant, client):
    """Calling DELETE /ingest/files with wrong password must return 401."""
    response = client.delete(
        "/ingest/files?source=manual/test.pdf",
        headers={"X-Admin-Password": "wrongpassword"},
    )
    assert response.status_code == 401
    assert "Mật khẩu" in response.json()["detail"]


@patch("app.clients.qdrant_client.QdrantClient")
def test_delete_inbox_file_success_with_header(mock_qdrant_cls, client, tmp_path, monkeypatch):
    """Calling DELETE /ingest/files with valid password in header succeeds."""
    mock_instance = MagicMock()
    mock_qdrant_cls.return_value = mock_instance

    mock_settings = SimpleNamespace(
        ingest_folder=str(tmp_path),
        admin_password="admin",
        gdrive_archive_dir=str(tmp_path / "gdrive"),
        telegram_archive_dir=str(tmp_path / "telegram"),
        email_archive_dir=str(tmp_path / "email"),
        s3_archive_dir=str(tmp_path / "s3"),
    )
    monkeypatch.setattr("app.api.routes.ingest.settings", mock_settings)

    test_file = tmp_path / "manual" / "test.pdf"
    test_file.parent.mkdir(parents=True, exist_ok=True)
    test_file.write_text("dummy content")

    response = client.delete(
        "/ingest/files?source=manual/test.pdf",
        headers={"X-Admin-Password": "admin"},
    )
    assert response.status_code == 200
    assert test_file.exists() is False
    mock_instance.delete_by_source.assert_called_once_with("manual/test.pdf")


@patch("app.clients.qdrant_client.QdrantClient")
def test_delete_inbox_file_success_with_query_param(mock_qdrant_cls, client, tmp_path, monkeypatch):
    """Calling DELETE /ingest/files with valid password in query param succeeds."""
    mock_instance = MagicMock()
    mock_qdrant_cls.return_value = mock_instance

    mock_settings = SimpleNamespace(
        ingest_folder=str(tmp_path),
        admin_password="admin",
        gdrive_archive_dir=str(tmp_path / "gdrive"),
        telegram_archive_dir=str(tmp_path / "telegram"),
        email_archive_dir=str(tmp_path / "email"),
        s3_archive_dir=str(tmp_path / "s3"),
    )
    monkeypatch.setattr("app.api.routes.ingest.settings", mock_settings)

    test_file = tmp_path / "manual" / "test.pdf"
    test_file.parent.mkdir(parents=True, exist_ok=True)
    test_file.write_text("dummy content")

    response = client.delete(
        "/ingest/files?source=manual/test.pdf&password=admin"
    )
    assert response.status_code == 200
    assert test_file.exists() is False
    mock_instance.delete_by_source.assert_called_once_with("manual/test.pdf")


def test_verify_admin_password_success(client):
    """Calling POST /ingest/verify-admin with valid password succeeds."""
    response = client.post(
        "/ingest/verify-admin",
        headers={"X-Admin-Password": settings.admin_password},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_verify_admin_password_failure(client):
    """Calling POST /ingest/verify-admin with wrong password returns 401."""
    response = client.post(
        "/ingest/verify-admin",
        headers={"X-Admin-Password": "wrongpassword"},
    )
    assert response.status_code == 401
    assert "Mật khẩu" in response.json()["detail"]
