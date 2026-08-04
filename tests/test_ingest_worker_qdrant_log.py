"""
Unit test cho log Qdrant riêng trên dashboard (_publish_qdrant_log) — cạnh log
của các nguồn thu thập (inbox/gdrive/s3/email/telegram).

Trọng tâm: event phải mang ``event_type: "qdrant_log"`` (để frontend định
tuyến đúng cột, không lẫn vào map `documents`), và chỉ được phát đúng lúc
Qdrant THẬT SỰ bị ghi/xóa — không phát trùng lặp ở mọi step.
"""

from __future__ import annotations

import json

from app.workers.ingest_worker import IngestWorker


def _make_worker() -> IngestWorker:
    """Bỏ qua __init__ (cần Kafka/Redis thật) — chỉ test method thuần."""
    return IngestWorker.__new__(IngestWorker)


def test_publish_qdrant_log_payload_shape(mocker):
    mock_redis = mocker.patch("app.workers.ingest_worker.job_store")

    IngestWorker._publish_qdrant_log(
        file_path="gdrive/a.pdf",
        stage="Upsert",
        message="Upsert 190 điểm cho 'gdrive/a.pdf'",
    )

    mock_redis.redis.publish.assert_called_once()
    channel, raw = mock_redis.redis.publish.call_args[0]
    assert channel == "pipeline_updates"
    payload = json.loads(raw)
    assert payload["event_type"] == "qdrant_log"
    assert payload["file_path"] == "gdrive/a.pdf"
    assert payload["filename"] == "a.pdf"
    assert payload["stage"] == "Upsert"
    assert "190" in payload["message"]


def test_publish_qdrant_log_swallows_redis_errors(mocker):
    """Log Qdrant lỗi (Redis sập) KHÔNG được raise — best-effort, giống mọi
    đường phát pipeline_updates khác trong worker."""
    mock_redis = mocker.patch("app.workers.ingest_worker.job_store")
    mock_redis.redis.publish.side_effect = RuntimeError("Redis sập")

    IngestWorker._publish_qdrant_log(
        file_path="a.pdf", stage="Upsert", message="x"
    )  # không raise


def test_process_doc_emits_qdrant_log_only_on_indexing_step(mocker):
    """`_emit_step` (closure trong `_process_doc`) phải gọi `_publish_qdrant_log`
    ĐÚNG 1 LẦN khi step='indexing' — KHÔNG gọi cho 'chunking'/'embedding', vì đó
    là lúc `process_document_file` thật sự vừa qdrant_client.upsert() xong."""
    worker = _make_worker()
    worker.embedder = object()
    worker.qdrant = object()

    captured_on_step = {}

    def _fake_process_document_file(**kwargs):
        captured_on_step["on_step"] = kwargs["on_step"]
        return {"action": "created", "chunks_count": 190}

    mocker.patch(
        "app.workers.ingest_worker.process_document_file",
        side_effect=_fake_process_document_file,
    )
    mocker.patch.object(IngestWorker, "_publish_pipeline_update")
    publish_qdrant_log = mocker.patch.object(IngestWorker, "_publish_qdrant_log")

    worker._process_doc("gdrive/a.pdf", "nội dung", {"content_hash": "h"})

    on_step = captured_on_step["on_step"]
    on_step("chunking", "Đã cắt 190 chunks", 190)
    on_step("embedding", "Đang nhúng vector 190 chunks", 190)
    publish_qdrant_log.assert_not_called()

    on_step("indexing", "Đã ghi 190 điểm vào Qdrant", 190)
    publish_qdrant_log.assert_called_once_with(
        file_path="gdrive/a.pdf",
        stage="Upsert",
        message="Upsert 190 điểm cho 'gdrive/a.pdf'",
    )
