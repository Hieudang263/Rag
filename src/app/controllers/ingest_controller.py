"""
Ingest Controller – điều phối business logic tầng ingestion.
"""
from __future__ import annotations

import time

from app.clients.qdrant_client import QdrantClient, QdrantPoint, make_point_id
from app.core.config import settings
from app.schemas.chunking import ChunkItem, ChunkRequest, ChunkResponse
from app.services.chunking_service import Chunker
from app.services.embedding_service import OllamaEmbedder
from app.services.reader_service import FolderReader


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


def run_ingestion() -> dict:
    """
    Luồng ingestion đồng bộ (sync):
      1. Đọc tất cả file TXT/MD từ INGEST_FOLDER
      2. Chunk từng file
      3. Sinh embedding qua Ollama
      4. Upsert vector vào Qdrant

    Returns
    -------
    dict tóm tắt kết quả: files_found, files_processed, total_chunks_upserted, errors.
    """
    t0 = time.monotonic()

    reader = FolderReader(settings.ingest_folder)
    embedder = OllamaEmbedder()
    client = QdrantClient()

    files = reader.read_all()
    client.ensure_collection()

    total_chunks = 0
    errors: list[dict] = []

    for doc_file in files:
        try:
            chunker = Chunker(
                chunk_size=settings.chunk_size,
                chunk_overlap=settings.chunk_overlap,
                strategy=settings.chunk_strategy,
            )
            split_result = chunker.split(doc_file.content, source=doc_file.source)

            points: list[QdrantPoint] = []
            for chunk in split_result.chunks:
                vector = embedder.embed(chunk.text)
                points.append(
                    QdrantPoint(
                        id=make_point_id(doc_file.source, chunk.index),
                        vector=vector,
                        payload={
                            "source": doc_file.source,
                            "chunk_index": chunk.index,
                            "text": chunk.text,
                            "char_start": chunk.char_start,
                            "char_end": chunk.char_end,
                        },
                    )
                )

            client.upsert(points)
            total_chunks += len(points)
        except Exception as exc:
            errors.append({"source": doc_file.source, "error": str(exc)})

    elapsed_ms = round((time.monotonic() - t0) * 1000, 2)
    status = "completed" if not errors else "partial"

    return {
        "status": status,
        "files_found": len(files),
        "files_processed": len(files) - len(errors),
        "total_chunks_upserted": total_chunks,
        "elapsed_ms": elapsed_ms,
        "errors": errors,
    }
