"""
Pydantic schemas cho RAG API (/rag/ask).
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.schemas.search import SearchResultItem


class RagAskRequest(BaseModel):
    question: str = Field(
        ..., min_length=1, description="Câu hỏi cần trả lời dựa trên tài liệu đã ingest."
    )
    top_k: int | None = Field(
        default=None, gt=0, le=20, description="Số chunk tối đa dùng làm context (mặc định TOP_K)."
    )


class RagAskResponse(BaseModel):
    answer: str = Field(..., description="Câu trả lời, hoặc thông báo nếu chưa có dữ liệu.")
    confidence: str = Field(..., description="Mức độ tin cậy, hoặc 'no_data' nếu index rỗng.")
    sources: list[SearchResultItem] = Field(
        default_factory=list, description="Các chunk được dùng làm context, rỗng nếu chưa có dữ liệu."
    )