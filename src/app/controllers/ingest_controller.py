"""
Ingest Controller – điều phối business logic tầng ingestion.
"""

from __future__ import annotations

from app.clients.qdrant_client import QdrantClient
from app.core.config import settings
from app.schemas.chunking import ChunkItem, ChunkRequest, ChunkResponse
from app.services.chunking_service import LangChainMultiChunker as Chunker
from app.services.embedding_service import OllamaEmbedder
from app.services.ingest_pipeline import process_document_file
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


def run_ingest_preview(dry_run: bool = True) -> dict:
    """
    Chạy toàn bộ pipeline ingestion đồng bộ (đọc → dedup check → chunk → embed
    → upsert) qua ``process_document_file``, dùng cho ``POST /ingest/run?dry_run=true``.

    Khi ``dry_run=True``: mọi bước đều chạy thật (kể cả gọi Ollama sinh
    embedding) để ước tính chính xác, chỉ riêng bước ghi vào Qdrant
    (delete/upsert) bị bỏ qua — không có side effect nào lên vector count.
    """
    reader = FolderReader(settings.ingest_folder)
    embedder = OllamaEmbedder()
    client = QdrantClient()
    client.ensure_collection()

    files = reader.read_all()

    estimated_chunks = 0
    files_new = 0
    files_skipped_duplicate = 0
    files_to_update = 0
    vectors_to_create = 0
    vectors_to_delete = 0
    # Gộp sẵn các file bị bỏ qua ở khâu đọc/parse (vd PDF bản scan cần OCR).
    errors: list[dict] = list(reader.skipped)

    for doc_file in files:
        try:
            result = process_document_file(
                source=doc_file.source,
                content=doc_file.content,
                identity=doc_file.identity,
                embedder=embedder,
                qdrant_client=client,
                chunk_size=settings.chunk_size,
                chunk_overlap=settings.chunk_overlap,
                chunk_strategy=settings.chunk_strategy,
                dry_run=dry_run,
            )
        except Exception as exc:
            errors.append({"source": doc_file.source, "error": str(exc)})
            continue

        if result["action"] == "created":
            files_new += 1
            estimated_chunks += result["chunks_count"]
            vectors_to_create += result["chunks_count"]
        elif result["action"] == "updated":
            files_to_update += 1
            estimated_chunks += result["chunks_count"]
            vectors_to_create += result["chunks_count"]
            vectors_to_delete += result["old_vector_count"]
        elif result["action"] == "skipped_duplicate":
            files_skipped_duplicate += 1
        # "skipped_empty": file rỗng sau chunk, không tính vào bucket nào.

    return {
        "estimated_chunks": estimated_chunks,
        "files_new": files_new,
        "files_skipped_duplicate": files_skipped_duplicate,
        "files_to_update": files_to_update,
        "vectors_to_create": vectors_to_create,
        "vectors_to_delete": vectors_to_delete,
        "dry_run": dry_run,
        "errors": errors,
    }
