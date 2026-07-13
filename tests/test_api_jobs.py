from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


@patch("app.api.routes.jobs.job_store.get_job")
def test_get_job_not_found(mock_get_job, client):
    mock_get_job.return_value = None
    response = client.get("/jobs/non-existent-id")
    assert response.status_code == 404
    assert "Job non-existent-id not found" in response.json()["detail"]


@patch("app.api.routes.jobs.job_store.get_job")
def test_get_job_success(mock_get_job, client):
    mock_get_job.return_value = {
        "job_id": "test-api-job-1",
        "status": "succeeded",
        "created_at": "2026-07-07T10:00:00.000000+00:00",
        "started_at": "2026-07-07T10:00:01.000000+00:00",
        "finished_at": "2026-07-07T10:00:05.000000+00:00",
        "duration_seconds": 4.0,
        "docs_total": 10,
        "docs_processed": 8,
        "docs_failed": 2,
    }

    response = client.get("/jobs/test-api-job-1")
    assert response.status_code == 200

    data = response.json()
    assert data["job_id"] == "test-api-job-1"
    assert data["status"] == "succeeded"
    assert data["docs_total"] == 10
    assert data["docs_processed"] == 8
    assert data["docs_failed"] == 2
    assert data["started_at"] is not None
    assert data["finished_at"] is not None
    assert data["duration_seconds"] == 4.0
    assert data["error_message"] is None


@patch("app.api.routes.jobs.job_store.get_job")
def test_retry_job_not_found(mock_get_job, client):
    mock_get_job.return_value = None
    response = client.post("/jobs/missing-id/retry")
    assert response.status_code == 404
    assert "Job missing-id not found" in response.json()["detail"]


@patch("app.api.routes.jobs.job_store.get_job")
def test_retry_job_conflict_running(mock_get_job, client):
    mock_get_job.return_value = {"job_id": "test-api-job-running", "status": "running"}
    response = client.post("/jobs/test-api-job-running/retry")
    assert response.status_code == 409
    assert "Cannot retry a job that is currently running" in response.json()["detail"]


@patch("app.api.routes.jobs.job_store.get_job")
def test_retry_job_conflict_queued(mock_get_job, client):
    mock_get_job.return_value = {"job_id": "test-api-job-queued", "status": "queued"}
    response = client.post("/jobs/test-api-job-queued/retry")
    assert response.status_code == 409
    assert "Cannot retry a job that is currently queued" in response.json()["detail"]


@patch("app.api.routes.jobs.job_store.get_job")
def test_retry_job_invalid_status_succeeded(mock_get_job, client):
    mock_get_job.return_value = {
        "job_id": "test-api-job-succeeded",
        "status": "succeeded",
    }
    response = client.post("/jobs/test-api-job-not-failed/retry")
    
    # In ra để user thấy tận mắt
    print(f"\n[OUTPUT] Mã lỗi thực tế: {response.status_code}")
    print(f"[OUTPUT] Dữ liệu JSON thực tế: {response.json()}")
    print("[EXPECT] Kỳ vọng mã lỗi là 400 và có chữ 'Only FAILED jobs can be retried'")
    
    assert response.status_code == 400
    assert "Only FAILED jobs can be retried" in response.json()["detail"]


@patch("app.core.celery_app.celery_app.send_task")
@patch("app.api.routes.jobs.job_store.create_job")
@patch("app.api.routes.jobs.job_store.get_job")
def test_retry_job_success(mock_get_job, mock_create_job, mock_send_task, client):
    job_id = "test-failed-job"
    mock_get_job.return_value = {
        "job_id": job_id,
        "status": "failed",
        "error_message": "Some crash",
    }

    response = client.post(f"/jobs/{job_id}/retry")

    assert response.status_code == 202
    data = response.json()
    assert "new_job_id" in data
    assert "retry-" in data["new_job_id"]
    assert data["message"] == "Job retried and enqueued successfully."

    # Verify celery task was sent
    mock_send_task.assert_called_once()
    assert mock_send_task.call_args[0][0] == "app.tasks.ingest.ingest_task"
    assert "kwargs" in mock_send_task.call_args[1]
    assert mock_send_task.call_args[1]["kwargs"]["job_id"] == data["new_job_id"]

    # Verify job was created in redis (via job_store)
    mock_create_job.assert_called_once_with(data["new_job_id"], retry_of=job_id)


@patch("app.api.routes.jobs.job_store.list_jobs")
def test_list_jobs(mock_list_jobs, client):
    mock_list_jobs.return_value = [
        {
            "job_id": "job1",
            "status": "succeeded",
            "created_at": "2026-07-07T10:00:00.000000+00:00",
        },
        {
            "job_id": "job2",
            "status": "running",
            "created_at": "2026-07-07T10:05:00.000000+00:00",
        },
    ]

    # Test without filter
    response = client.get("/jobs")
    assert response.status_code == 200
    assert response.json()["total_count"] == 2
    assert len(response.json()["items"]) == 2

    # Test with status filter
    response = client.get("/jobs?status=running")
    assert response.status_code == 200
    assert response.json()["total_count"] == 1
    assert response.json()["items"][0]["job_id"] == "job2"
