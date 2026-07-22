"""
Hybrid Retriever
================
Truy hồi hybrid = dense (cosine) + sparse (BM25) hợp nhất bằng RRF.

Dùng chung cho cả MultiQueryService (RAG) lẫn search_controller (/search).

Thiết kế điểm số:
  - ``SearchResultItem.score`` = **cosine** của nhánh dense (0.0 nếu chunk chỉ
    khớp ở nhánh sparse). Giữ nguyên thang cosine để guardrail rag_min_score còn
    ý nghĩa (chống hallucination).
  - ``metadata["rrf_score"]`` = điểm RRF dùng để **xếp hạng** kết quả cuối.

Nếu ``settings.hybrid_enabled=False`` → chỉ dense (tương thích hành vi cũ).
"""

from __future__ import annotations

from typing import Any

from app.core.config import settings
from app.schemas.search import MAX_EXCERPT_CHARS, SearchResultItem
from app.services.rank_fusion import reciprocal_rank_fusion


def _to_item(doc_id: str, payload: dict, cosine: float, rrf: float) -> SearchResultItem:
    text = payload.get("text", "")
    return SearchResultItem(
        chunk_id=str(doc_id),
        doc_id=payload.get("doc_id", ""),
        source_file=payload.get("source_file", ""),
        score=cosine,
        excerpt=text[:MAX_EXCERPT_CHARS],
        metadata={
            "rrf_score": rrf,
            "version": payload.get("version"),
            "ingest_date": payload.get("ingest_date"),
            "content_hash": payload.get("content_hash"),
            "chunk_index": payload.get("chunk_index"),
            "char_start": payload.get("char_start"),
            "char_end": payload.get("char_end"),
            "file_size_bytes": payload.get("file_size_bytes"),
        },
    )


def hybrid_retrieve(
    client: Any,
    embedder: Any,
    sparse_encoder: Any,
    query: str,
    top_k: int,
) -> list[SearchResultItem]:
    """
    Truy hồi 1 câu truy vấn.

    - Dense-only (hybrid tắt): embed → search_dense → top_k.
    - Hybrid: search_dense + search_sparse (mỗi nhánh lấy prefetch_limit) →
      RRF fusion → top_k. score=cosine, metadata.rrf_score=điểm RRF.
    """
    dense_vec = embedder.embed(query, is_query=True)

    if not settings.hybrid_enabled:
        hits = client.search_dense(dense_vec, top_k)
        return [
            _to_item(
                str(h.get("id", "")),
                h.get("payload") or {},
                h.get("score", 0.0),
                h.get("score", 0.0),
            )
            for h in hits
        ]

    prefetch = settings.hybrid_prefetch_limit
    dense_hits = client.search_dense(dense_vec, prefetch)

    sparse = sparse_encoder.encode_query(query)
    sparse_hits = client.search_sparse(sparse, prefetch) if sparse else []

    by_id: dict[str, dict] = {}
    cosine: dict[str, float] = {}
    for h in dense_hits:
        hid = str(h.get("id", ""))
        by_id[hid] = h
        cosine[hid] = h.get("score", 0.0)
    for h in sparse_hits:
        hid = str(h.get("id", ""))
        by_id.setdefault(hid, h)

    dense_rank = [str(h.get("id", "")) for h in dense_hits]
    sparse_rank = [str(h.get("id", "")) for h in sparse_hits]
    fused = reciprocal_rank_fusion([dense_rank, sparse_rank], k=settings.rrf_k)

    results: list[SearchResultItem] = []
    for doc_id, rrf in fused[:top_k]:
        hit = by_id[doc_id]
        results.append(
            _to_item(doc_id, hit.get("payload") or {}, cosine.get(doc_id, 0.0), rrf)
        )
    return results
