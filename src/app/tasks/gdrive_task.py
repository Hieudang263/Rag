"""
Celery Task for Google Drive Sync
=================================
"""

from __future__ import annotations

import logging
import uuid

from app.core.celery_app import celery_app
from app.core.config import settings
from app.services.gdrive_service import GoogleDriveSyncService

logger = logging.getLogger(__name__)


@celery_app.task(bind=True, acks_late=True)
def sync_gdrive_task(self, folder_id: str | None = None) -> dict:
    """
    Celery Task đồng bộ file từ Google Drive về inbox local
    và tự động kích hoạt Ingestion.
    """
    logger.info("Bắt đầu Celery Task sync_gdrive_task...")
    sync_service = GoogleDriveSyncService()
    res = sync_service.sync_folder(folder_id=folder_id)

    if res.get("status") == "error":
        logger.error("Đồng bộ Google Drive thất bại: %s", res.get("message"))
        return res

    downloaded = res.get("downloaded", 0)
    deleted = res.get("deleted", 0)
    logger.info(
        "Đã đồng bộ xong: %s file mới/cập nhật, %s file đã xóa.",
        downloaded,
        deleted,
    )

    # Kích hoạt Ingest Ingress (Kafka Event / Celery Fallback)
    job_id = str(uuid.uuid4())
    event_payload = {
        "event_type": "FolderIngestionRequested",
        "job_id": job_id,
        "folder_path": settings.ingest_folder,
        "source_type": "GDRIVE_SYNC_TASK",
    }

    try:
        # Thử đẩy event vào Kafka
        import asyncio

        from app.clients.kafka_client import kafka_producer

        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None

        if loop and loop.is_running():
            loop.create_task(
                kafka_producer.send_event(
                    topic=settings.kafka_topic_ingestion,
                    value=event_payload,
                    key=job_id,
                )
            )
        else:
            asyncio.run(
                kafka_producer.send_event(
                    topic=settings.kafka_topic_ingestion,
                    value=event_payload,
                    key=job_id,
                )
            )
        res["ingest_job_id"] = job_id
        res["ingest_mode"] = "kafka_event_stream"
    except Exception as exc:
        logger.info(
            "GDrive task: Kafka event stream không khả dụng (%s), "
            "chuyển sang Celery direct fallback.",
            exc,
        )
        from app.tasks.ingest import ingest_task

        ingest_task.apply_async(
            kwargs={"job_id": job_id, "folder_path": settings.ingest_folder}
        )
        res["ingest_job_id"] = job_id
        res["ingest_mode"] = "celery_fallback"

    return res
