from fastapi import APIRouter, Query, HTTPException
from pydantic import BaseModel
from typing import List, Dict, Any, Optional

from app.clients.qdrant_client import QdrantClient
from app.services.embedding_service import OllamaEmbedder

router = APIRouter()

MAX_TOP_K = 20


class SearchResultItem(BaseModel):
    id: str | int
    score: float
    payload: Dict[str, Any]


class SearchResponse(BaseModel):
    results: List[SearchResultItem]
    message: Optional[str] = None


@router.get("/search", response_model=SearchResponse)
async def search_documents(
    q: str = Query(..., description="Query string cần tìm kiếm ngữ nghĩa"),
    top_k: int = Query(5, description="Số lượng kết quả tối đa muốn trả về"),
):
    if not q.strip():
        raise HTTPException(status_code=400, detail="Query string cannot be empty")

    if top_k > MAX_TOP_K:
        raise HTTPException(
            status_code=400,
            detail=f"top_k must not exceed {MAX_TOP_K} (received {top_k})",
        )

    try:
        # 1. Embed query bằng CÙNG model đã dùng để embed tài liệu
        embedder = OllamaEmbedder()
        query_vector = embedder.embed(q)

        # 2. Query Qdrant lấy top_k điểm gần nhất
        qdrant = QdrantClient()
        hits = qdrant.search(query_vector=query_vector, limit=top_k)

        # 3. DB rỗng / không có kết quả nào phù hợp
        if not hits:
            return SearchResponse(
                results=[],
                message=(
                    "Không tìm thấy kết quả nào. Database có thể đang rỗng — "
                    "hãy nạp dữ liệu trước bằng POST /ingest/run."
                ),
            )

        # 4. Đảm bảo sort giảm dần theo score
        hits_sorted = sorted(hits, key=lambda h: h["score"], reverse=True)

        return SearchResponse(
            results=[
                SearchResultItem(
                    id=hit["id"],
                    score=hit["score"],
                    payload=hit.get("payload") or {},
                )
                for hit in hits_sorted
            ],
            message=None,
        )

    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Internal Server Error: {exc}") from exc