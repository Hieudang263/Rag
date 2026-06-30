"""
Ingest Router – các endpoint liên quan đến nạp và xử lý tài liệu.
"""
from __future__ import annotations

from fastapi import APIRouter, status

from app.controllers.ingest_controller import chunk_text, run_ingestion
from app.schemas.chunking import ChunkRequest, ChunkResponse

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
    summary="Chạy ingestion đồng bộ từ folder mount",
    description=(
        "Đọc toàn bộ file TXT/MD từ thư mục `INGEST_FOLDER`, "
        "chunk, sinh embedding qua Ollama và upsert vào Qdrant. "
        "Trả về tóm tắt: số file, số chunk, lỗi (nếu có)."
    ),
)
def ingest_run() -> dict:
    return run_ingestion()
