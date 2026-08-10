"""
Ingestion Dispatch
==================
Logic dùng chung để khởi tạo 1 batch ingestion streaming: tạo job, set docs_total,
chuyển ``running`` rồi phát per-file event vào Kafka ``document-file-events``.
Được cả ``POST /ingest/run`` lẫn ``POST /jobs/{id}/retry`` tái dùng.

Worker (``IngestWorker``) cộng dồn counter và tự finalize khi đủ ``docs_total`` —
thay cơ chế chord ``finalize_ingest_job`` của Celery.
"""

from __future__ import annotations

import logging
import uuid

from app.clients.kafka_client import kafka_producer
from app.clients.qdrant_client import make_doc_id
from app.core.config import settings
from app.core.job_store import job_store
from app.schemas.streaming import ChangeType, FileIngestEvent

logger = logging.getLogger(__name__)


class FolderBusyError(Exception):
    """Đã có job khác đang chạy cho folder này (folder lock bị chiếm)."""


class KafkaEmitError(Exception):
    """Không phát được event vào Kafka (broker unavailable)."""


async def emit_file_events(sources: list[str], job_id: str) -> None:
    """Phát 1 ``FileIngestEvent`` cho mỗi file (key Kafka = doc_id)."""
    for source in sources:
        if job_id:
            job_store.set_file_status(job_id, source, "queued")
        event = FileIngestEvent(
            doc_id=make_doc_id(source),
            source_path=source,
            change_type=ChangeType.CREATED,
            job_id=job_id,
        )
        await kafka_producer.send_event(
            topic=settings.kafka_topic_file_events,
            value=event.to_kafka_value(),
            key=event.doc_id,
        )


async def start_batch_ingestion(sources: list[str], retry_of: str = "") -> dict:
    """Tạo job + phát per-file event. Raise ``FolderBusyError`` nếu lock bị chiếm,
    ``KafkaEmitError`` nếu phát event lỗi (đã nhả lock + fail job)."""
    job_id = (
        f"retry-{uuid.uuid4().hex[:8]}-{retry_of}" if retry_of else str(uuid.uuid4())
    )

    if not job_store.acquire_folder_lock(settings.ingest_folder, job_id):
        logger.warning(
            "Job '%s' bị từ chối — folder '%s' đang có job khác chạy (lock bị chiếm).",
            job_id,
            settings.ingest_folder,
        )
        raise FolderBusyError("A job is already running for this folder.")

    job_store.create_job(job_id, retry_of=retry_of)
    job_store.set_docs_total(job_id, len(sources))

    # Folder rỗng → hoàn tất ngay.
    if not sources:
        job_store.update_job_status(job_id, "running")
        job_store.finalize_job(job_id, "succeeded", 0, 0, 0, 0)
        job_store.release_folder_lock(settings.ingest_folder, job_id)
        return {"job_id": job_id, "status": "succeeded", "docs_total": 0}

    job_store.update_job_status(job_id, "running")
    try:
        await emit_file_events(sources, job_id)
    except Exception as exc:  # noqa: BLE001 - Kafka unavailable
        logger.error(
            "Job '%s' thất bại khi phát event vào Kafka: %s", job_id, exc
        )
        job_store.update_job_status(
            job_id, "failed", error_message=f"failed to emit events: {exc}"
        )
        job_store.release_folder_lock(settings.ingest_folder, job_id)
        raise KafkaEmitError(str(exc)) from exc

    return {
        "job_id": job_id,
        "status": "queued",
        "mode": "kafka_file_stream",
        "docs_total": len(sources),
        "topic": settings.kafka_topic_file_events,
    }
