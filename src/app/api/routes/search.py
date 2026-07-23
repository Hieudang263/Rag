"""
Search Router – tìm kiếm dense retrieval trên các chunk đã index.
"""

from __future__ import annotations

from fastapi import APIRouter, Query, status

from app.controllers.search_controller import search_documents
from app.core.config import settings
from app.schemas.search import SearchResultItem

router = APIRouter(tags=["search"])


@router.get(
    "/search",
    response_model=list[SearchResultItem],
    status_code=status.HTTP_200_OK,
    summary="Tìm kiếm chunk liên quan (dense retrieval)",
    description=(
        "Embed câu truy vấn qua Ollama, tìm top-k chunk gần nhất trong Qdrant. "
        "Kết quả sắp xếp theo score giảm dần; trả về mảng rỗng nếu chưa có "
        "dữ liệu nào được index."
    ),
)
def search(
    q: str = Query(..., min_length=1, description="Câu truy vấn cần tìm kiếm."),
    top_k: int | None = Query(
        default=None,
        gt=0,
        le=20,
        description="Số kết quả tối đa (mặc định TOP_K, tối đa 20).",
    ),
) -> list[SearchResultItem]:
    effective_top_k = top_k if top_k is not None else settings.top_k
    return search_documents(query=q, top_k=effective_top_k)
