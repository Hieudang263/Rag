"""
Pydantic schemas cho Search API.
"""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

MAX_EXCERPT_CHARS = 2000


class SearchResultItem(BaseModel):
    """Một kết quả tìm kiếm — luôn lấy excerpt từ text gốc của chunk, không sinh
    bởi LLM."""

    chunk_id: str = Field(..., description="ID của điểm vector (chunk) trong Qdrant.")
    doc_id: str = Field(..., description="ID ổn định của tài liệu gốc.")
    source_file: str = Field(..., description="Đường dẫn tương đối của file nguồn.")
    score: float = Field(..., description="Điểm tương đồng (cosine) từ Qdrant.")
    excerpt: str = Field(
        ..., max_length=MAX_EXCERPT_CHARS, description="Đoạn trích text gốc của chunk."
    )
    metadata: dict[str, Any] = Field(
        default_factory=dict,
        description="Metadata bổ sung: version, ingest_date, content_hash, ...",
    )


class SearchStatus(str, Enum):
    """Phân biệt rõ 2 tình huống trước đây đều trả ``[]`` im lặng như nhau."""

    OK = "ok"
    EMPTY_CORPUS = "empty_corpus"
    """Chưa có tài liệu nào được index (collection rỗng/chưa tồn tại)."""
    NO_MATCH = "no_match"
    """Đã có dữ liệu nhưng không chunk nào khớp câu truy vấn."""


class SearchResponse(BaseModel):
    """Envelope trả về của ``GET /search`` — luôn HTTP 200, ``status`` cho biết
    lý do khi ``results`` rỗng thay vì để caller tự đoán."""

    status: SearchStatus = Field(..., description="ok | empty_corpus | no_match.")
    message: str | None = Field(
        default=None,
        description="Thông báo dễ hiểu khi status khác 'ok'; None khi có kết quả.",
    )
    total: int = Field(..., description="Số kết quả trả về (len(results)).")
    total_documents: int = Field(
        ...,
        description="Tổng số tài liệu duy nhất đang index (theo content_hash).",
    )
    results: list[SearchResultItem] = Field(default_factory=list)
