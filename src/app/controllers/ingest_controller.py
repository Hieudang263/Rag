"""
Ingest Controller – điều phối business logic tầng ingestion.
"""
from __future__ import annotations

from app.core.config import settings
from app.schemas.chunking import ChunkItem, ChunkRequest, ChunkResponse
from app.services.chunking_service import Chunker


def chunk_text(request: ChunkRequest) -> ChunkResponse:
    """
    Điều phối yêu cầu chunking:
      - Ưu tiên dùng chunk_size/chunk_overlap từ request body (per-request override).
      - Nếu không có → fallback về CHUNK_SIZE / CHUNK_OVERLAP trong Settings.

    Parameters
    ----------
    request : ChunkRequest đã được validate bởi Pydantic.

    Returns
    -------
    ChunkResponse chứa danh sách chunk và metadata.
    """
    effective_chunk_size = request.chunk_size if request.chunk_size is not None else settings.chunk_size
    effective_chunk_overlap = request.chunk_overlap if request.chunk_overlap is not None else settings.chunk_overlap

    chunker = Chunker(
        chunk_size=effective_chunk_size,
        chunk_overlap=effective_chunk_overlap,
    )

    result = chunker.split(text=request.text, source=request.source or "")

    chunk_items = [
        ChunkItem(
            index=c.index,
            text=c.text,
            size=c.size,
            char_start=c.char_start,
            char_end=c.char_end,
        )
        for c in result.chunks
    ]

    return ChunkResponse(
        source=result.source,
        chunk_size=result.chunk_size,
        chunk_overlap=result.chunk_overlap,
        total_chunks=result.total_chunks,
        chunks=chunk_items,
    )
