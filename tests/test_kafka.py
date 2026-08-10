import json
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

from app.clients.kafka_client import KafkaProducerClient
from app.main import app
from app.schemas.streaming import FileIngestEvent
from app.workers.ingest_worker import IngestWorker


def _msg(value: dict | bytes, offset: int = 1) -> MagicMock:
    m = MagicMock()
    m.value = value if isinstance(value, bytes) else json.dumps(value).encode("utf-8")
    m.offset = offset
    m.topic = "document-file-events"
    m.key = b"key"
    return m


def _event(**kw) -> dict:
    base = {
        "doc_id": "doc:gdrive/a.txt",
        "source_path": "gdrive/a.txt",
        "change_type": "created",
    }
    base.update(kw)
    return FileIngestEvent(**base).to_kafka_value()


@pytest.mark.asyncio
async def test_kafka_producer_client_send_event():
    producer_mock = MagicMock()
    send_mock = AsyncMock(return_value=MagicMock(partition=0, offset=12))
    producer_mock.send_and_wait = send_mock

    client = KafkaProducerClient(bootstrap_servers="localhost:9092")
    client._producer = producer_mock

    res = await client.send_event("test-topic", {"event_type": "TestEvent"}, key="k1")
    assert res.offset == 12
    send_mock.assert_called_once_with(
        "test-topic", value={"event_type": "TestEvent"}, key="k1"
    )


@pytest.mark.asyncio
async def test_ingest_worker_created_commits_and_counts(mocker):
    worker = IngestWorker()
    worker.consumer = AsyncMock()

    # Per-file xử lý thành công → action created.
    mocker.patch.object(
        worker, "_handle_created_modified", return_value={"action": "created"}
    )
    inc = mocker.patch(
        "app.workers.ingest_worker.job_store.increment_and_maybe_finalize"
    )

    await worker.process_message(_msg(_event(job_id="job-1"), offset=100))

    # Commit offset sau khi xử lý xong (At-Least-Once).
    worker.consumer.commit.assert_awaited_once()
    # Đếm counter 'processed' cho đúng job.
    inc.assert_called_once()
    assert inc.call_args.args[0] == "job-1"
    assert inc.call_args.args[1] == "processed"


@pytest.mark.asyncio
async def test_ingest_worker_removed_deletes_vectors(mocker):
    worker = IngestWorker()
    worker.consumer = AsyncMock()
    delete_mock = mocker.patch.object(worker.qdrant, "delete_by_source")

    await worker.process_message(_msg(_event(change_type="removed"), offset=101))

    delete_mock.assert_called_once_with("gdrive/a.txt")
    worker.consumer.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_ingest_worker_invalid_json_to_dlq(mocker):
    worker = IngestWorker()
    worker.consumer = AsyncMock()
    dlq = mocker.patch(
        "app.workers.ingest_worker.kafka_producer.send_event", new_callable=AsyncMock
    )

    await worker.process_message(_msg(b"NOT_JSON", offset=102))

    dlq.assert_awaited_once()
    assert dlq.call_args.args[0] == worker.dlq_topic
    worker.consumer.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_ingest_worker_processing_failure_to_dlq(mocker):
    worker = IngestWorker()
    worker.consumer = AsyncMock()
    # Lỗi hạ tầng lặp lại → hết retry → DLQ + đếm 'failed'.
    mocker.patch.object(
        worker, "_handle_created_modified", side_effect=RuntimeError("Qdrant down")
    )
    mocker.patch("app.workers.ingest_worker.asyncio.sleep", new_callable=AsyncMock)
    dlq = mocker.patch(
        "app.workers.ingest_worker.kafka_producer.send_event", new_callable=AsyncMock
    )
    inc = mocker.patch(
        "app.workers.ingest_worker.job_store.increment_and_maybe_finalize"
    )

    await worker.process_message(_msg(_event(job_id="job-2"), offset=103))

    dlq.assert_awaited_once()
    assert inc.call_args.args[1] == "failed"
    # Vẫn commit để giải phóng partition (đã chuyển sang DLQ).
    worker.consumer.commit.assert_awaited_once()


def test_api_ingest_event_requires_valid_file_event(mocker):
    mocker.patch(
        "app.clients.kafka_client.kafka_producer.send_event", new_callable=AsyncMock
    )
    test_client = TestClient(app)

    # Thiếu source_path → 400.
    bad = test_client.post("/ingest/event", json={"doc_id": "doc-001"})
    assert bad.status_code == 400

    # Hợp lệ → 202 + accepted.
    ok = test_client.post(
        "/ingest/event",
        json={"doc_id": "doc:x/a.txt", "source_path": "x/a.txt"},
    )
    assert ok.status_code == 202
    assert ok.json()["status"] == "accepted"
