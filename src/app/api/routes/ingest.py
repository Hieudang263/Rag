"""
Ingest Router – các endpoint liên quan đến nạp và xử lý tài liệu.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, Query, status

from app.controllers.ingest_controller import (
    chunk_text,
    preview_ingestion,
    run_ingest_preview,
)
from app.core.config import settings
from app.core.job_store import job_store
from app.schemas.chunking import ChunkRequest, ChunkResponse
from app.tasks.ingest import ingest_task

router = APIRouter(prefix="/ingest", tags=["ingestion"])


@router.post(
    "/chunk",
    response_model=ChunkResponse,
    status_code=status.HTTP_200_OK,
    summary="Chia nhỏ văn bản (Chunking)",
    description=(
        "Nhận một đoạn văn bản và trả về danh sách các chunk đã được chia nhỏ. "
        "Tham số `chunk_size` và `chunk_overlap` có thể ghi đè giá trị mặc định "
        "từ biến môi trường `CHUNK_SIZE` / `CHUNK_OVERLAP`."
    ),
)
def chunk_document(body: ChunkRequest) -> ChunkResponse:
    """
    **POST /ingest/chunk**

    - **text**: Nội dung văn bản cần chia nhỏ (bắt buộc).
    - **source**: Tên / đường dẫn tài liệu gốc (tuỳ chọn, dùng cho metadata).
    - **chunk_size**: Kích thước tối đa mỗi chunk tính bằng ký tự (tuỳ chọn,
      mặc định lấy từ biến môi trường `CHUNK_SIZE`).
    - **chunk_overlap**: Số ký tự trùng lặp giữa 2 chunk liền kề (tuỳ chọn,
      mặc định lấy từ biến môi trường `CHUNK_OVERLAP`).
    """
    return chunk_text(body)


@router.post(
    "/run",
    status_code=status.HTTP_200_OK,
    summary="Chạy ingestion bất đồng bộ từ folder mount (Kafka/Celery Ingress)",
    description=(
        "Đọc toàn bộ file từ thư mục `INGEST_FOLDER`, "
        "chunk, sinh embedding qua Ollama và upsert vào Qdrant. "
        "Phát event vào Kafka Topic 'document-ingestion-events' (hoặc fallback Celery)."
    ),
)
async def ingest_run(
    dry_run: bool = Query(
        default=False,
        description="Nếu true, trả về ước tính xem trước mà không ghi vào Qdrant.",
    ),
) -> dict:
    if dry_run:
        return run_ingest_preview(dry_run=True)

    job_id = str(uuid.uuid4())

    event_payload = {
        "event_type": "FolderIngestionRequested",
        "job_id": job_id,
        "folder_path": settings.ingest_folder,
        "source_type": "REST_API",
    }

    try:
        from app.clients.kafka_client import kafka_producer

        await kafka_producer.send_event(
            topic=settings.kafka_topic_ingestion,
            value=event_payload,
            key=job_id,
        )
        return {
            "job_id": job_id,
            "status": "queued",
            "mode": "kafka_event_stream",
            "topic": settings.kafka_topic_ingestion,
        }
    except Exception as kafka_exc:
        # Fallback trực tiếp sang Celery nếu Kafka unavailable
        if not job_store.acquire_folder_lock(settings.ingest_folder, job_id):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A job is already running for this folder.",
            ) from kafka_exc

        job_store.create_job(job_id)

        try:
            ingest_task.apply_async(
                kwargs={"job_id": job_id, "folder_path": settings.ingest_folder}
            )
        except Exception as exc:
            job_store.release_folder_lock(settings.ingest_folder, job_id)
            job_store.update_job_status(
                job_id, "failed", error_message=f"failed to enqueue: {exc}"
            )
            return {
                "job_id": job_id,
                "status": "failed",
                "error": f"Kafka & Celery unavailable: {kafka_exc} | {exc}",
            }

        return {
            "job_id": job_id,
            "status": "queued",
            "mode": "celery_fallback",
        }


@router.post(
    "/event",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Đẩy trực tiếp event nạp tài liệu vào Kafka (CDC / S3 / External Hook)",
)
async def ingest_event(event: dict) -> dict:
    """
    **POST /ingest/event**
    Nhận payload event dạng JSON và phát trực tiếp vào Kafka Topic
    `document-ingestion-events`.
    """
    if "event_type" not in event:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Payload thiếu trường bắt buộc 'event_type'.",
        )

    job_id = event.get("job_id") or str(uuid.uuid4())
    event["job_id"] = job_id

    try:
        from app.clients.kafka_client import kafka_producer

        await kafka_producer.send_event(
            topic=settings.kafka_topic_ingestion,
            value=event,
            key=job_id,
        )
        return {
            "job_id": job_id,
            "status": "accepted",
            "topic": settings.kafka_topic_ingestion,
        }
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Không thể phát event vào Kafka: {exc}",
        ) from exc


@router.get(
    "/preview",
    status_code=status.HTTP_200_OK,
    summary="Xem plain text sau khi parse",
    description=(
        "Xem trước nội dung plain text đã trích từ các file trong `INGEST_FOLDER` — "
        "chính là text sẽ nạp vào chunk → embed → LLM. Không có `source` → liệt kê mọi "
        "file kèm đoạn preview; có `source` → trả toàn bộ text của file đó."
    ),
)
def ingest_preview(
    source: str | None = Query(
        default=None,
        description="Đường dẫn tương đối của file cần xem full text (tuỳ chọn).",
    ),
    max_chars: int = Query(
        default=500, gt=0, description="Độ dài đoạn preview khi liệt kê."
    ),
) -> dict:
    try:
        return preview_ingestion(source=source, max_chars=max_chars)
    except LookupError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                f"Không tìm thấy/đọc được file '{source}' trong INGEST_FOLDER. "
                "Gọi /ingest/preview không kèm source để xem danh sách file hợp lệ."
            ),
        ) from None


@router.post(
    "/gdrive",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Đồng bộ file từ Google Drive và kích hoạt Ingestion",
    description=(
        "Kích hoạt Celery Task tải file từ Google Drive folder "
        "về inbox và nạp vào Vector DB."
    ),
)
def ingest_gdrive(
    folder_id: str | None = Query(
        default=None,
        description=(
            "ID thư mục Google Drive "
            "(nếu để trống sẽ dùng GDRIVE_FOLDER_ID trong env)."
        ),
    ),
) -> dict:
    from app.tasks.gdrive_task import sync_gdrive_task

    target_folder_id = folder_id or settings.gdrive_folder_id
    if not target_folder_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Thiếu ID thư mục Google Drive. Vui lòng truyền tham số folder_id "
                "hoặc cấu hình GDRIVE_FOLDER_ID trong file .env."
            ),
        )

    task = sync_gdrive_task.apply_async(kwargs={"folder_id": target_folder_id})
    return {
        "task_id": task.id,
        "status": "queued",
        "folder_id": target_folder_id,
        "message": "Đã tạo task đồng bộ Google Drive ngầm.",
    }
