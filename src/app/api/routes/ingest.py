"""
Ingest Router – các endpoint liên quan đến nạp và xử lý tài liệu.

Kiến trúc Kafka-native (đã bỏ Celery): mọi ingestion đi qua topic
``document-file-events`` — 1 event = 1 file — được ``IngestWorker`` tiêu thụ.
POST /ingest/run enumerate folder rồi phát per-file event (RAM bounded).
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, File, HTTPException, Query, UploadFile, status

from app.clients.kafka_client import kafka_producer
from app.controllers.ingest_controller import (
    chunk_text,
    preview_ingestion,
    run_ingest_preview,
)
from app.core.config import settings
from app.schemas.chunking import ChunkRequest, ChunkResponse
from app.schemas.streaming import FileIngestEvent
from app.services.ingestion_dispatch import (
    FolderBusyError,
    KafkaEmitError,
    start_batch_ingestion,
)
from app.services.reader_service import FolderReader

router = APIRouter(prefix="/ingest", tags=["ingestion"])


async def _run_batch(sources: list[str]) -> dict:
    """Gọi dispatch dùng chung, map lỗi domain → HTTP status."""
    try:
        return await start_batch_ingestion(sources)
    except FolderBusyError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    except KafkaEmitError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Không thể phát event vào Kafka: {exc}",
        ) from exc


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
    """**POST /ingest/chunk** – xem OpenAPI docs cho chi tiết tham số."""
    return chunk_text(body)


@router.post(
    "/run",
    status_code=status.HTTP_200_OK,
    summary="Chạy ingestion streaming per-file từ folder mount",
    description=(
        "Enumerate toàn bộ file trong `INGEST_FOLDER` rồi phát 1 event/1 file vào "
        "Kafka topic `document-file-events`. `IngestWorker` tiêu thụ per-file "
        "(chunk → embed → upsert Qdrant), RAM bounded. Với `dry_run=true`: chạy đồng "
        "bộ ước tính, KHÔNG ghi Qdrant."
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

    sources = FolderReader(settings.ingest_folder).list_sources()
    return await _run_batch(sources)


@router.post(
    "/event",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Đẩy trực tiếp 1 per-file event vào Kafka (CDC / S3 / External Hook)",
    description=(
        "Nhận payload `FileIngestEvent` (doc_id, source_path, change_type...) và phát "
        "vào topic `document-file-events`."
    ),
)
async def ingest_event(event: dict) -> dict:
    """**POST /ingest/event** – phát 1 per-file event tùy biến (CDC/S3/hook)."""
    try:
        file_event = FileIngestEvent.from_kafka_value(event)
    except Exception as exc:  # noqa: BLE001 - validation
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Payload không phải FileIngestEvent hợp lệ: {exc}",
        ) from exc

    try:
        await kafka_producer.send_event(
            topic=settings.kafka_topic_file_events,
            value=file_event.to_kafka_value(),
            key=file_event.doc_id,
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Không thể phát event vào Kafka: {exc}",
        ) from exc

    return {
        "doc_id": file_event.doc_id,
        "status": "accepted",
        "topic": settings.kafka_topic_file_events,
    }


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
    summary="Đồng bộ Google Drive (rclone) rồi phát per-file event ingestion",
    description=(
        "Chạy rclone sync (download + reconcile vector mồ côi) đồng bộ, sau đó "
        "enumerate thư mục `gdrive/` và phát per-file event vào Kafka."
    ),
)
async def ingest_gdrive(
    folder_id: str | None = Query(
        default=None,
        description="ID thư mục Google Drive (mặc định: GDRIVE_FOLDER_ID trong env).",
    ),
) -> dict:
    from app.services.gdrive_service import GoogleDriveSyncService

    target_folder_id = folder_id or settings.gdrive_folder_id
    if not target_folder_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Thiếu ID thư mục Google Drive. Truyền folder_id hoặc cấu hình "
                "GDRIVE_FOLDER_ID trong .env."
            ),
        )

    # rclone sync là blocking (subprocess) → chạy trong threadpool.
    sync_service = GoogleDriveSyncService()
    sync_res = await asyncio.to_thread(
        sync_service.sync_folder, folder_id=target_folder_id
    )
    if sync_res.get("status") == "error":
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"rclone sync thất bại: {sync_res.get('message')}",
        )

    # Chỉ phát event cho các file thuộc namespace gdrive/.
    all_sources = FolderReader(settings.ingest_folder).list_sources()
    sources = [s for s in all_sources if s.startswith("gdrive/")]
    result = await _run_batch(sources)
    result["sync"] = sync_res
    return result


@router.post(
    "/upload",
    status_code=status.HTTP_200_OK,
    summary="Tải lên tài liệu mới và kích hoạt nạp (hoặc dry-run)",
    description=(
        "Tải lên 1 hoặc nhiều tài liệu (PDF, DOCX, CSV, TXT, ảnh OCR,...) "
        "vào thư mục `data/inbox/`. Có thể kích hoạt chạy nạp ngay lập tức "
        "(auto_run=true) hoặc kiểm tra thử với `dry_run=true`."
    ),
)
async def ingest_upload(
    files: Annotated[list[UploadFile], File(...)],
    auto_run: bool = Query(
        default=True,
        description="Tự động kích hoạt nạp tài liệu sau khi tải lên thành công.",
    ),
    dry_run: bool = Query(
        default=False,
        description=("Nếu true, chỉ xào ước tính chunk/vector mà không ghi Qdrant."),
    ),
) -> dict:
    """Tải lên file vào `settings.ingest_folder / manual` rồi tuỳ chọn nạp/dry_run."""
    inbox_dir = Path(settings.ingest_folder) / "manual"
    inbox_dir.mkdir(parents=True, exist_ok=True)

    saved_files = []
    for f in files:
        if not f.filename:
            continue
        dest_path = inbox_dir / f.filename
        content = await f.read()
        dest_path.write_bytes(content)
        saved_files.append(f"manual/{f.filename}")

    if not saved_files:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Không có file hợp lệ nào được tải lên.",
        )

    response_data = {
        "message": f"Đã tải lên {len(saved_files)} file thành công.",
        "uploaded_files": saved_files,
    }

    if dry_run:
        preview_result = run_ingest_preview(settings.ingest_folder)
        response_data["dry_run_preview"] = preview_result
    elif auto_run:
        job_data = await _run_batch(saved_files)
        response_data["job"] = job_data

    return response_data


@router.post(
    "/cdc/re-sync",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Phát lại toàn bộ CDC snapshot events từ PostgreSQL/Supabase",
    description=(
        "Đọc lại các bảng SQL (products, policies, reviews, categories) và bắn lại "
        "snapshot events vào Kafka để khôi phục vector CDC trong Qdrant khi reindex."
    ),
)
async def ingest_cdc_resync() -> dict:
    from app.services.cdc_resync_service import CDCResyncService

    resync_service = CDCResyncService()
    counts = await resync_service.resync_all()
    return {
        "status": "accepted",
        "message": "Đã phát lại toàn bộ CDC snapshot events vào Kafka",
        "counts": counts,
    }


@router.post(
    "/gdrive/reset-state",
    status_code=status.HTTP_200_OK,
    summary="Xóa Redis tracking state của GDrive (gdrive:seen & gdrive:in_flight)",
    description=(
        "Xóa sạch hash state gdrive:seen và cờ in_flight trong Redis để ép "
        "GDriveChangeDetector quét và nạp lại toàn bộ file trên Google Drive."
    ),
)
def reset_gdrive_state() -> dict:
    from app.services.gdrive_change_detector import GDriveChangeDetector

    detector = GDriveChangeDetector()
    deleted = detector.reset_seen_state()
    return {
        "status": "success",
        "message": f"Đã xóa {deleted} keys Redis tracking GDrive",
    }
