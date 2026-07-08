"""
Ingest Controller – điều phối business logic tầng ingestion.
"""

from __future__ import annotations

import time

from app.clients.qdrant_client import QdrantClient, QdrantPoint, make_point_id
from app.core.config import settings
from app.schemas.chunking import ChunkItem, ChunkRequest, ChunkResponse
from app.services.chunking_service import LangChainMultiChunker as Chunker
from app.services.embedding_service import OllamaEmbedder
from app.services.reader_service import FolderReader


def chunk_text(request: ChunkRequest) -> ChunkResponse:
    effective_chunk_size = (
        request.chunk_size if request.chunk_size is not None else settings.chunk_size
    )
    effective_chunk_overlap = (
        request.chunk_overlap
        if request.chunk_overlap is not None
        else settings.chunk_overlap
    )

    chunker = Chunker(
        chunk_size=effective_chunk_size,
        chunk_overlap=effective_chunk_overlap,
        strategy=settings.chunk_strategy,
    )

    documents = chunker.split(text=request.text, source=request.source or "")

    chunk_items = []
    cursor = 0
    for idx, doc in enumerate(documents):
        chunk_text_str = doc.page_content
        char_start = (
            request.text.find(chunk_text_str[:20], cursor) if chunk_text_str else cursor
        )
        if char_start == -1:
            char_start = cursor
        char_end = char_start + len(chunk_text_str)
        cursor = max(cursor, char_end - effective_chunk_overlap)

        chunk_items.append(
            ChunkItem(
                index=idx,
                text=chunk_text_str,
                size=len(chunk_text_str),
                char_start=char_start,
                char_end=char_end,
            )
        )

    return ChunkResponse(
        source=request.source or "",
        chunk_size=effective_chunk_size,
        chunk_overlap=effective_chunk_overlap,
        total_chunks=len(chunk_items),
        chunks=chunk_items,
    )


def preview_ingestion(source: str | None = None, max_chars: int = 500) -> dict:
    """
    Xem trước plain text sau khi parse — nội dung sẽ nạp vào chunk → embed → LLM.

    Không gọi Ollama/Qdrant, chỉ đọc/parse file (nhẹ, an toàn để gọi nhiều lần).

    Parameters
    ----------
    source : Nếu có → trả FULL text của file đó. Nếu None → liệt kê mọi file.
    max_chars : Độ dài đoạn preview khi liệt kê (mặc định 500).

    Returns
    -------
    dict: có ``source`` → {source, chars, text}; None → {files: [...], skipped: [...]}.

    Raises
    ------
    LookupError: ``source`` không đọc được trong INGEST_FOLDER.
    """
    reader = FolderReader(settings.ingest_folder)
    files = reader.read_all()

    if source is not None:
        for doc in files:
            if doc.source == source:
                return {
                    "source": doc.source,
                    "chars": len(doc.content),
                    "text": doc.content,
                }
        raise LookupError(source)

    return {
        "files": [
            {
                "source": doc.source,
                "chars": len(doc.content),
                "preview": doc.content[:max_chars],
            }
            for doc in files
        ],
        "skipped": reader.skipped,
    }


def run_ingestion() -> dict:
    t0 = time.monotonic()

    reader = FolderReader(settings.ingest_folder)
    embedder = OllamaEmbedder()
    client = QdrantClient()

    files = reader.read_all()
    client.ensure_collection()

    total_chunks = 0
    # Gộp sẵn các file bị bỏ qua ở khâu đọc/parse (vd PDF bản scan cần OCR).
    errors: list[dict] = list(reader.skipped)

    for doc_file in files:
        try:
            chunker = Chunker(
                chunk_size=settings.chunk_size,
                chunk_overlap=settings.chunk_overlap,
                strategy=settings.chunk_strategy,
            )
            documents = chunker.split(doc_file.content, source=doc_file.source)

            points: list[QdrantPoint] = []
            cursor = 0
            for idx, doc in enumerate(documents):
                chunk_text_str = doc.page_content
                char_start = (
                    doc_file.content.find(chunk_text_str[:20], cursor)
                    if chunk_text_str
                    else cursor
                )
                if char_start == -1:
                    char_start = cursor
                char_end = char_start + len(chunk_text_str)
                cursor = max(cursor, char_end - settings.chunk_overlap)

                vector = embedder.embed(chunk_text_str)
                points.append(
                    QdrantPoint(
                        id=make_point_id(doc_file.source, idx),
                        vector=vector,
                        payload={
                            "source": doc_file.source,
                            "chunk_index": idx,
                            "text": chunk_text_str,
                            "char_start": char_start,
                            "char_end": char_end,
                        },
                    )
                )

            client.upsert(points)
            total_chunks += len(points)
        except Exception as exc:
            errors.append({"source": doc_file.source, "error": str(exc)})

    elapsed_ms = round((time.monotonic() - t0) * 1000, 2)
    status = "completed" if not errors else "partial"

    skipped_count = len(reader.skipped)
    processing_errors = len(errors) - skipped_count

    return {
        "status": status,
        # Tổng file tìm thấy = đọc được + bị bỏ qua ở khâu parse (vd PDF scan).
        "files_found": len(files) + skipped_count,
        "files_processed": len(files) - processing_errors,
        "total_chunks_upserted": total_chunks,
        "elapsed_ms": elapsed_ms,
        "errors": errors,
    }
