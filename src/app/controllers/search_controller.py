"""
Search Controller – điều phối business logic tầng tìm kiếm (dense retrieval).
"""

from __future__ import annotations

from app.clients.qdrant_client import QdrantClient
from app.schemas.search import MAX_EXCERPT_CHARS, SearchResultItem
from app.services.embedding_service import OllamaEmbedder


def search_documents(query: str, top_k: int) -> list[SearchResultItem]:
    """
    Embed câu truy vấn, tìm top-k chunk gần nhất trong Qdrant và format kết quả.

    Trả về ``[]`` nếu chưa có vector nào được index (collection rỗng/chưa tồn tại).
    """
    embedder = OllamaEmbedder()
    client = QdrantClient()

    vector = embedder.embed(query, is_query=True)
    hits = client.search(vector, top_k)

    results: list[SearchResultItem] = []
    for hit in hits:
        payload = hit.get("payload") or {}
        text = payload.get("text", "")
        results.append(
            SearchResultItem(
                chunk_id=str(hit.get("id", "")),
                doc_id=payload.get("doc_id", ""),
                source_file=payload.get("source_file", ""),
                score=hit.get("score", 0.0),
                excerpt=text[:MAX_EXCERPT_CHARS],
                metadata={
                    "version": payload.get("version"),
                    "ingest_date": payload.get("ingest_date"),
                    "content_hash": payload.get("content_hash"),
                    "chunk_index": payload.get("chunk_index"),
                    "char_start": payload.get("char_start"),
                    "char_end": payload.get("char_end"),
                    "file_size_bytes": payload.get("file_size_bytes"),
                },
            )
        )

    # Qdrant đã trả về sorted theo score giảm dần, sort lại tường minh cho chắc chắn.
    results.sort(key=lambda item: item.score, reverse=True)
    return results
