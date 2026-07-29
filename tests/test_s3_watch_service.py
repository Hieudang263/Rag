"""
Unit tests cho S3WatchService: parse S3 event record -> FileIngestEvent, emit-then-
ack (delete_message CHỈ sau khi Kafka nhận event thành công), lọc extension không
hỗ trợ, và bỏ qua message body không hợp lệ.
"""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.schemas.streaming import ChangeType
from app.services.s3_watch_service import S3WatchService


def _make_service(mocker) -> S3WatchService:
    mocker.patch(
        "app.services.s3_watch_service.get_sqs_client", return_value=MagicMock()
    )
    service = S3WatchService()
    mocker.patch(
        "app.services.s3_watch_service.kafka_producer.send_event",
        new_callable=AsyncMock,
    )
    return service


def _s3_event_body(event_name: str, bucket: str, key: str) -> str:
    return json.dumps(
        {
            "Records": [
                {
                    "eventName": event_name,
                    "s3": {"bucket": {"name": bucket}, "object": {"key": key}},
                }
            ]
        }
    )


# ── _record_to_event ─────────────────────────────────────────────────────────


def test_object_created_builds_correct_event(mocker):
    service = _make_service(mocker)
    record = {
        "eventName": "ObjectCreated:Put",
        "s3": {"bucket": {"name": "documents"}, "object": {"key": "a/b.pdf"}},
    }
    event = service._record_to_event(record)
    assert event is not None
    assert event.change_type == ChangeType.CREATED
    assert event.source_path == "s3/documents/a/b.pdf"
    assert event.remote_ref == "s3://documents/a/b.pdf"
    assert event.connector == "s3"


def test_object_removed_builds_correct_event(mocker):
    service = _make_service(mocker)
    record = {
        "eventName": "ObjectRemoved:Delete",
        "s3": {"bucket": {"name": "documents"}, "object": {"key": "a/b.pdf"}},
    }
    event = service._record_to_event(record)
    assert event is not None
    assert event.change_type == ChangeType.REMOVED
    assert event.remote_ref is None
    assert event.connector == "s3"


def test_unsupported_extension_is_skipped(mocker):
    service = _make_service(mocker)
    record = {
        "eventName": "ObjectCreated:Put",
        "s3": {"bucket": {"name": "documents"}, "object": {"key": "a/b.exe"}},
    }
    assert service._record_to_event(record) is None


def test_url_encoded_key_is_decoded(mocker):
    service = _make_service(mocker)
    record = {
        "eventName": "ObjectCreated:Put",
        "s3": {"bucket": {"name": "documents"}, "object": {"key": "my+file.pdf"}},
    }
    event = service._record_to_event(record)
    assert event.source_path == "s3/documents/my file.pdf"


def test_unknown_event_name_is_skipped(mocker):
    service = _make_service(mocker)
    record = {
        "eventName": "ObjectRestore:Post",
        "s3": {"bucket": {"name": "documents"}, "object": {"key": "a/b.pdf"}},
    }
    assert service._record_to_event(record) is None


# ── poll_once (long-poll + emit-then-ack) ────────────────────────────────────


@pytest.mark.asyncio
async def test_poll_once_emits_and_acks(mocker):
    service = _make_service(mocker)
    mocker.patch.object(service, "_resolve_queue_url", return_value="http://queue")
    service.sqs.receive_message.return_value = {
        "Messages": [
            {
                "Body": _s3_event_body("ObjectCreated:Put", "documents", "a.pdf"),
                "ReceiptHandle": "rh-1",
            }
        ]
    }

    count = await service.poll_once()

    assert count == 1
    service.sqs.delete_message.assert_called_once_with(
        QueueUrl="http://queue", ReceiptHandle="rh-1"
    )


@pytest.mark.asyncio
async def test_poll_once_no_ack_when_emit_fails(mocker):
    service = _make_service(mocker)
    mocker.patch.object(service, "_resolve_queue_url", return_value="http://queue")
    service.sqs.receive_message.return_value = {
        "Messages": [
            {
                "Body": _s3_event_body("ObjectCreated:Put", "documents", "a.pdf"),
                "ReceiptHandle": "rh-1",
            }
        ]
    }
    from app.services import s3_watch_service as mod

    mod.kafka_producer.send_event.side_effect = RuntimeError("kafka down")

    count = await service.poll_once()

    assert count == 0
    service.sqs.delete_message.assert_not_called()


@pytest.mark.asyncio
async def test_poll_once_no_messages(mocker):
    service = _make_service(mocker)
    mocker.patch.object(service, "_resolve_queue_url", return_value="http://queue")
    service.sqs.receive_message.return_value = {}

    count = await service.poll_once()

    assert count == 0
    service.sqs.delete_message.assert_not_called()


@pytest.mark.asyncio
async def test_invalid_json_body_is_skipped(mocker):
    service = _make_service(mocker)
    mocker.patch.object(service, "_resolve_queue_url", return_value="http://queue")
    service.sqs.receive_message.return_value = {
        "Messages": [{"Body": "not-json", "ReceiptHandle": "rh-1"}]
    }

    count = await service.poll_once()

    assert count == 0
    service.sqs.delete_message.assert_called_once()  # message rác vẫn ack để không kẹt queue
