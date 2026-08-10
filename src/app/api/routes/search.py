"""
Search Router – tìm kiếm dense retrieval trên các chunk đã index.
"""

from __future__ import annotations

from fastapi import APIRouter, Query, status

from app.controllers.search_controller import search_documents
from app.core.config import settings
from app.schemas.search import SearchResponse

router = APIRouter(tags=["search"])


@router.get(
    "/search",
    response_model=SearchResponse,
    status_code=status.HTTP_200_OK,
    summary="Tìm kiếm chunk liên quan (dense retrieval)",
    description=(
        "Embed câu truy vấn qua Ollama, tìm top-k chunk gần nhất trong Qdrant. "
        "Kết quả sắp xếp theo score giảm dần. Luôn trả HTTP 200; ``status`` phân "
        "biệt rõ 'empty_corpus' (chưa index tài liệu nào) với 'no_match' (có dữ "
        "liệu nhưng không khớp truy vấn) thay vì trả mảng rỗng im lặng như nhau."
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
) -> SearchResponse:
    effective_top_k = top_k if top_k is not None else settings.top_k
    return search_documents(query=q, top_k=effective_top_k)
