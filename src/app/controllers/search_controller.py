"""
Search Controller – điều phối business logic tầng tìm kiếm (Hybrid: dense + BM25).
"""

from __future__ import annotations

from app.clients.qdrant_client import QdrantClient
from app.schemas.search import SearchResponse, SearchStatus
from app.services.embedding_service import OllamaEmbedder
from app.services.retriever import hybrid_retrieve
from app.services.sparse_encoder import SparseEncoder

MSG_EMPTY_CORPUS = "Chưa có dữ liệu nào được index. Hãy tải tài liệu lên trước."
MSG_NO_MATCH = "Không tìm thấy kết quả phù hợp với truy vấn."


def search_documents(query: str, top_k: int) -> SearchResponse:
    """
    Hybrid search: kết hợp dense (ngữ nghĩa) + sparse BM25 (từ khoá), xếp hạng
    bằng RRF. Nếu HYBRID_ENABLED=false → thoái lui về dense-only.

    Trả về ``SearchResponse`` với ``status`` phân biệt rõ 2 tình huống trước đây
    đều là ``[]`` im lặng như nhau:
      - ``empty_corpus``: chưa có tài liệu nào được index (collection rỗng/chưa
        tồn tại) — kiểm tra trước, KHÔNG gọi embedder/Qdrant search để tránh phí
        một lượt embed vô ích.
      - ``no_match``: đã có dữ liệu nhưng không chunk nào khớp câu truy vấn.
    """
    client = QdrantClient()

    if client.count_points() == 0:
        return SearchResponse(
            status=SearchStatus.EMPTY_CORPUS,
            message=MSG_EMPTY_CORPUS,
            total=0,
            total_documents=0,
            results=[],
        )

    embedder = OllamaEmbedder()
    sparse_encoder = SparseEncoder()
    results = hybrid_retrieve(client, embedder, sparse_encoder, query, top_k)

    if not results:
        return SearchResponse(
            status=SearchStatus.NO_MATCH,
            message=MSG_NO_MATCH,
            total=0,
            total_documents=client.count_unique_documents(),
            results=[],
        )

    return SearchResponse(
        status=SearchStatus.OK,
        message=None,
        total=len(results),
        total_documents=client.count_unique_documents(),
        results=results,
    )
