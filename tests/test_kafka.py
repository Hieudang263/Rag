import json
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

from app.clients.kafka_client import KafkaProducerClient
from app.main import app
from app.services.kafka_consumer import KafkaConsumerService


@pytest.mark.asyncio
async def test_kafka_producer_client_send_event(mocker):
    producer_mock = MagicMock()
    send_mock = AsyncMock()
    send_mock.return_value = MagicMock(partition=0, offset=12)
    producer_mock.send_and_wait = send_mock

    client = KafkaProducerClient(bootstrap_servers="localhost:9092")
    client._producer = producer_mock

    res = await client.send_event("test-topic", {"event_type": "TestEvent"}, key="k1")
    assert res.offset == 12
    send_mock.assert_called_once_with(
        "test-topic", value={"event_type": "TestEvent"}, key="k1"
    )


@pytest.mark.asyncio
async def test_kafka_consumer_valid_message(mocker):
    service = KafkaConsumerService()
    service.consumer = AsyncMock()
    service.consumer.commit = AsyncMock()

    mocker.patch("app.core.job_store.job_store.acquire_folder_lock", return_value=True)
    mocker.patch("app.core.job_store.job_store.create_job", return_value=True)
    ingest_mock = mocker.patch("app.tasks.ingest.ingest_task.apply_async")

    msg = MagicMock()
    msg.value = json.dumps(
        {
            "event_type": "FolderIngestionRequested",
            "job_id": "job-123",
            "folder_path": "/app/data/inbox",
        }
    ).encode("utf-8")
    msg.offset = 100

    await service.process_message(msg)

    ingest_mock.assert_called_once_with(
        kwargs={"job_id": "job-123", "folder_path": "/app/data/inbox"}
    )
    service.consumer.commit.assert_called_once()


@pytest.mark.asyncio
async def test_kafka_consumer_invalid_json_dlq(mocker):
    service = KafkaConsumerService()
    service.consumer = AsyncMock()
    service.consumer.commit = AsyncMock()

    dlq_mock = mocker.patch(
        "app.clients.kafka_client.kafka_producer.send_event", new_callable=AsyncMock
    )

    msg = MagicMock()
    msg.value = b"NOT_VALID_JSON"
    msg.offset = 101

    await service.process_message(msg)

    dlq_mock.assert_called_once()
    assert dlq_mock.call_args[0][0] == service.dlq_topic
    service.consumer.commit.assert_called_once()


@pytest.mark.asyncio
async def test_kafka_consumer_redis_error_no_commit(mocker):
    service = KafkaConsumerService()
    service.consumer = AsyncMock()
    service.consumer.commit = AsyncMock()

    mocker.patch(
        "app.core.job_store.job_store.acquire_folder_lock",
        side_effect=RuntimeError("Redis connection lost"),
    )

    msg = MagicMock()
    msg.value = json.dumps(
        {"event_type": "FolderIngestionRequested", "job_id": "job-err"}
    ).encode("utf-8")
    msg.offset = 102

    await service.process_message(msg)

    # Offset MUST NOT be committed on processing error
    service.consumer.commit.assert_not_called()


def test_api_ingest_event(mocker):
    send_mock = AsyncMock()
    mocker.patch("app.clients.kafka_client.kafka_producer.send_event", new=send_mock)

    test_client = TestClient(app)
    response = test_client.post(
        "/ingest/event",
        json={"event_type": "CDCInsert", "doc_id": "doc-001"},
    )

    assert response.status_code == 202
    res_data = response.json()
    assert res_data["status"] == "accepted"
    assert "job_id" in res_data
