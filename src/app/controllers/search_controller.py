"""
Search Controller – điều phối business logic tầng tìm kiếm (Hybrid: dense + BM25).
"""

from __future__ import annotations

from app.clients.qdrant_client import QdrantClient
from app.schemas.search import SearchResultItem
from app.services.embedding_service import OllamaEmbedder
from app.services.retriever import hybrid_retrieve
from app.services.sparse_encoder import SparseEncoder


def search_documents(query: str, top_k: int) -> list[SearchResultItem]:
    """
    Hybrid search: kết hợp dense (ngữ nghĩa) + sparse BM25 (từ khoá), xếp hạng
    bằng RRF. Nếu HYBRID_ENABLED=false → thoái lui về dense-only.

    Trả về ``[]`` nếu chưa có vector nào được index (collection rỗng/chưa tồn tại).
    """
    client = QdrantClient()
    embedder = OllamaEmbedder()
    sparse_encoder = SparseEncoder()

    return hybrid_retrieve(client, embedder, sparse_encoder, query, top_k)
