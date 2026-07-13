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
    summary="Chạy ingestion bất đồng bộ từ folder mount",
    description=(
        "Đọc toàn bộ file TXT/MD từ thư mục `INGEST_FOLDER`, "
        "chunk, sinh embedding qua Ollama và upsert vào Qdrant. "
        "Xử lý bất đồng bộ (Celery Fan-out), trả về job_id dưới 500ms. "
        "Với `dry_run=true`: chạy đồng bộ toàn bộ pipeline (đọc, chunk, embed) "
        "nhưng KHÔNG ghi vào Qdrant, trả về ước tính ngay lập tức."
    ),
)
def ingest_run(
    dry_run: bool = Query(
        default=False,
        description=(
            "Nếu true, ước tính những gì sẽ xảy ra (files mới/thay đổi/trùng, "
            "số chunk/vector) mà không ghi gì vào Qdrant."
        ),
    ),
) -> dict:
    if dry_run:
        return run_ingest_preview(dry_run=True)

    job_id = str(uuid.uuid4())

    # Check lock before creating Job
    if not job_store.acquire_folder_lock(settings.ingest_folder, job_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A job is already running for this folder.",
        )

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
        return {"job_id": job_id, "status": "failed", "error": "Broker unavailable"}

    return {"job_id": job_id, "status": "queued"}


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
