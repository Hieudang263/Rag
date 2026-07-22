"""
Unit tests for sync_gdrive_task
"""

from unittest.mock import AsyncMock

from app.tasks.gdrive_task import sync_gdrive_task


def test_sync_gdrive_task_kafka_success(mocker):
    mocker.patch(
        "app.tasks.gdrive_task.GoogleDriveSyncService.sync_folder",
        return_value={"status": "success", "downloaded": 2, "skipped": 0},
    )
    send_mock = AsyncMock()
    mocker.patch("app.clients.kafka_client.kafka_producer.send_event", new=send_mock)

    res = sync_gdrive_task(folder_id="test_folder_123")
    assert res["status"] == "success"
    assert res["ingest_mode"] == "kafka_event_stream"
    assert "ingest_job_id" in res
    send_mock.assert_called_once()


def test_sync_gdrive_task_kafka_fallback(mocker):
    mocker.patch(
        "app.tasks.gdrive_task.GoogleDriveSyncService.sync_folder",
        return_value={"status": "success", "downloaded": 0, "skipped": 1},
    )
    mocker.patch(
        "app.clients.kafka_client.kafka_producer.send_event",
        side_effect=RuntimeError("Kafka broker down"),
    )
    apply_async_mock = mocker.patch("app.tasks.ingest.ingest_task.apply_async")

    res = sync_gdrive_task(folder_id="test_folder_123")
    assert res["status"] == "success"
    assert res["ingest_mode"] == "celery_fallback"
    assert "ingest_job_id" in res
    apply_async_mock.assert_called_once()
