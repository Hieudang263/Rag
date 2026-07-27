"""Chuyển đổi từ scripts/test_ingest.sh và scripts/test_retry.sh sang pytest

module.
"""

from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


@patch("app.api.routes.ingest.start_batch_ingestion", new_callable=AsyncMock)
@patch("app.api.routes.ingest.FolderReader")
def test_ingest_run_endpoint(mock_reader_cls, mock_start_batch, client):
    mock_reader = mock_reader_cls.return_value
    mock_reader.list_sources.return_value = ["file1.pdf", "file2.docx"]
    mock_start_batch.return_value = {
        "job_id": "job-abc",
        "status": "queued",
        "docs_total": 2,
    }

    response = client.post("/ingest/run")
    assert response.status_code == 200
    data = response.json()
    assert data["job_id"] == "job-abc"
    assert data["docs_total"] == 2


@patch("app.api.routes.ingest.preview_ingestion")
def test_ingest_preview_endpoint(mock_preview, client):
    mock_preview.return_value = {
        "files": ["file1.pdf", "file2.docx"],
        "total": 2,
    }

    response = client.get("/ingest/preview")
    assert response.status_code == 200
    assert response.json()["total"] == 2


@patch("app.services.ingestion_dispatch.start_batch_ingestion", new_callable=AsyncMock)
@patch("app.services.reader_service.FolderReader.list_sources")
@patch("app.api.routes.jobs.job_store.get_job")
def test_job_retry_endpoint(mock_get_job, mock_list_sources, mock_start_batch, client):
    mock_get_job.return_value = {
        "job_id": "failed-job-1",
        "status": "failed",
        "error_message": "Network drop",
    }
    mock_list_sources.return_value = ["file1.pdf"]
    mock_start_batch.return_value = {
        "job_id": "retry-12345678-failed-job-1",
        "status": "queued",
        "docs_total": 1,
    }

    response = client.post("/jobs/failed-job-1/retry")
    assert response.status_code == 202
    data = response.json()
    assert "retry-" in data["new_job_id"]


@patch("app.api.routes.ingest.settings")
@patch("app.api.routes.ingest._run_batch", new_callable=AsyncMock)
def test_ingest_upload_endpoint(mock_run_batch, mock_settings, client, tmp_path):
    mock_settings.ingest_folder = str(tmp_path)
    mock_run_batch.return_value = {"job_id": "upload-job-1", "status": "queued"}

    file_content = b"Hello world demo upload"
    files = [("files", ("test_doc.txt", file_content, "text/plain"))]
    response = client.post("/ingest/upload?auto_run=true", files=files)
    assert response.status_code == 200
    data = response.json()
    assert "manual/test_doc.txt" in data["uploaded_files"]
    assert data["job"]["job_id"] == "upload-job-1"


@patch("app.api.routes.ingest.settings")
@patch("app.api.routes.ingest.run_ingest_preview")
def test_ingest_upload_dry_run(mock_preview, mock_settings, client, tmp_path):
    mock_settings.ingest_folder = str(tmp_path)
    mock_preview.return_value = {"files_new": 1, "estimated_chunks": 5}

    file_content = b"Hello dry run"
    files = [("files", ("test_dry.txt", file_content, "text/plain"))]
    response = client.post("/ingest/upload?dry_run=true", files=files)
    assert response.status_code == 200
    data = response.json()
    assert "manual/test_dry.txt" in data["uploaded_files"]
    assert data["dry_run_preview"]["estimated_chunks"] == 5
