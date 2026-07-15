"""
Pydantic schemas cho Search API.
"""

from __future__ import annotations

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
