from unittest.mock import patch

import fakeredis
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.schemas.job import JobStatus
from app.services.job_manager import JobManager


# Override the get_job_manager dependency to use FakeRedis
@pytest.fixture
def fake_redis_client():
    return fakeredis.FakeRedis(decode_responses=True)


@pytest.fixture
def fake_job_manager(fake_redis_client):
    return JobManager(redis_client=fake_redis_client)


@pytest.fixture
def client(fake_job_manager):
    # Dependency override in FastAPI
    from app.api.routes.jobs import get_job_manager

    app.dependency_overrides[get_job_manager] = lambda: fake_job_manager
    yield TestClient(app)
    # Clear overrides after test
    app.dependency_overrides.clear()


def test_get_job_not_found(client):
    response = client.get("/jobs/non-existent-id")
    assert response.status_code == 404
    assert "Job non-existent-id not found" in response.json()["detail"]


def test_get_job_success(client, fake_job_manager):
    # 1. Create a dummy job
    job_id = "test-api-job-1"
    fake_job_manager.create_job(job_id)

    # 2. Update it to simulate running and completing
    fake_job_manager.update_status(job_id, JobStatus.RUNNING)
    fake_job_manager.update_status(
        job_id,
        JobStatus.SUCCEEDED,
        result={"docs_total": 10, "docs_processed": 8, "docs_failed": 2},
    )

    # 3. Call API
    response = client.get(f"/jobs/{job_id}")
    assert response.status_code == 200

    # 4. Assert response payload
    data = response.json()
    assert data["job_id"] == job_id
    assert data["status"] == "SUCCEEDED"
    assert data["docs_total"] == 10
    assert data["docs_processed"] == 8
    assert data["docs_failed"] == 2
    assert data["started_at"] is not None
    assert data["finished_at"] is not None
    assert data["duration_seconds"] is not None
    assert data["error_message"] is None


def test_retry_job_not_found(client):
    response = client.post("/jobs/missing-id/retry")
    assert response.status_code == 404
    assert "Job missing-id not found" in response.json()["detail"]


def test_retry_job_not_failed(client, fake_job_manager):
    job_id = "test-api-job-not-failed"
    fake_job_manager.create_job(job_id)
    # Status is currently QUEUED
    response = client.post(f"/jobs/{job_id}/retry")
    assert response.status_code == 400
    assert "Only FAILED jobs can be retried" in response.json()["detail"]


@patch("app.core.celery_app.celery_app.send_task")
def test_retry_job_success(mock_send_task, client, fake_job_manager):
    # Create a failed job
    job_id = "test-failed-job"
    fake_job_manager.create_job(job_id)
    fake_job_manager.update_status(job_id, JobStatus.RUNNING)
    fake_job_manager.update_status(job_id, JobStatus.FAILED, error="Some crash")

    # Call API to retry
    response = client.post(f"/jobs/{job_id}/retry")

    # Assert
    assert response.status_code == 202
    data = response.json()
    assert "new_job_id" in data
    assert "retry-" in data["new_job_id"]
    assert data["message"] == "Job retried and enqueued successfully."

    # Check that celery send_task was called correctly
    mock_send_task.assert_called_once_with(
        "app.tasks.ingest_task", args=[data["new_job_id"]]
    )

    # Check that the new job exists in redis
    new_job = fake_job_manager.get_job(data["new_job_id"])
    assert new_job.status == JobStatus.QUEUED
