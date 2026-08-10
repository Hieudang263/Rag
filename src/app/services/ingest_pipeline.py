"""
Ingest Pipeline
===============
Hàm xử lý 1 file dùng chung cho cả job Celery thật (dry_run=False) lẫn preview
đồng bộ (dry_run=True). Luồng luôn giống nhau — FileReader → dedup check →
Chunker → Embedder → Upserter — chỉ khác ở bước cuối: khi ``dry_run=True``,
Upserter (delete/upsert vào Qdrant) bị bỏ qua nên không có side effect nào lên
Qdrant, còn Embedder vẫn chạy thật để estimate chính xác số chunk sẽ tạo ra.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime
from typing import Any

from app.clients.qdrant_client import QdrantPoint, make_doc_id, make_point_id
from app.core.config import settings
from app.services.chunking_service import Chunker
from app.services.sparse_encoder import SparseEncoder

logger = logging.getLogger(__name__)

# Callback báo tiến độ từng bước: (step, message, chunks_count).
# Truyền vào thay vì import thẳng IngestWorker._publish_pipeline_update để tránh
# import vòng (ingest_worker đã import module này) và để nhánh dry-run/preview
# KHÔNG phát event giả lên dashboard.
StepCallback = Callable[[str, str, int], None]


def process_document_file(
    source: str,
    content: str,
    identity: dict,
    embedder: Any,
    qdrant_client: Any,
    chunk_size: int,
    chunk_overlap: int,
    chunk_strategy: str,
    dry_run: bool = False,
    on_step: StepCallback | None = None,
) -> dict:
    """
    Xử lý 1 file qua toàn bộ pipeline.

    ``on_step``: callback tuỳ chọn báo tiến độ (``chunking`` → ``embedding`` →
    ``indexing``) để dashboard vẽ được luồng document đi qua đủ các node. ``None``
    (mặc định, dùng cho dry-run/preview) = không phát gì.

    Returns
    -------
    dict với các khoá:
        file (str), status ("ok"|"skipped"), action
        ("created"|"updated"|"skipped_duplicate"|"skipped_duplicate_content"|
        "skipped_empty"), chunks_count (int), old_vector_count (int).
    """

    def _step(step: str, message: str, chunks_count: int = 0) -> None:
        """Log ra terminal + gọi on_step (nếu có, báo tiến độ cho dashboard).
        Log luôn chạy kể cả khi on_step=None (nhánh dry-run/preview) — trước đây
        nhánh này hoàn toàn im lặng ở các bước chunking/embedding/indexing."""
        logger.info("[%s] '%s': %s", step, source, message)
        if on_step is None:
            return
        try:
            on_step(step, message, chunks_count)
        except Exception as exc:  # noqa: BLE001 - best-effort
            logger.warning("Lỗi phát step '%s' cho '%s': %s", step, source, exc)

    logger.info("[parse] '%s': đã đọc xong (%d ký tự), bắt đầu dedup/chunk", source, len(content))

    existing = qdrant_client.find_by_source(source)

    if existing and existing.get("content_hash") == identity["content_hash"]:
        return {
            "file": source,
            "status": "skipped",
            "action": "skipped_duplicate",
            "chunks_count": 0,
            "old_vector_count": 0,
        }

    if not existing:
        # Nguồn này CHƯA từng ingest — kiểm tra nội dung đã tồn tại ở nguồn
        # KHÁC chưa (vd cùng file up qua cả Telegram lẫn Drive). Nếu có, gắn
        # nguồn này làm alias thay vì embed + lưu thêm 1 bản trùng.
        content_match = qdrant_client.find_by_content_hash(identity["content_hash"])
        if content_match and content_match.get("source_file") != source:
            if not dry_run:
                qdrant_client.add_source_alias(identity["content_hash"], source)
            return {
                "file": source,
                "status": "skipped",
                "action": "skipped_duplicate_content",
                "chunks_count": 0,
                "old_vector_count": 0,
            }

    chunker = Chunker(
        chunk_size=chunk_size, chunk_overlap=chunk_overlap, strategy=chunk_strategy
    )
    split_result = chunker.split(content, source=source)

    if not split_result.chunks:
        return {
            "file": source,
            "status": "skipped",
            "action": "skipped_empty",
            "chunks_count": 0,
            "old_vector_count": 0,
        }

    chunk_total = len(split_result.chunks)
    _step("chunking", f"Đã cắt {chunk_total} chunks", chunk_total)

    action = "updated" if existing else "created"
    old_vector_count = qdrant_client.count_by_source(source) if existing else 0
    doc_id = existing.get("doc_id") if existing else make_doc_id(source)
    version = int(existing.get("version", 0)) + 1 if existing else 1
    ingest_date = datetime.now().astimezone().isoformat()

    points: list[QdrantPoint] = []
    # Micro-batch embedding: gom EMBED_BATCH_SIZE chunk/lần gọi Ollama /api/embed.
    BATCH_SIZE = settings.embed_batch_size
    sparse_encoder = SparseEncoder()

    # Phát MỘT event trước vòng lặp (không phát theo từng batch) để số event là
    # hằng số, không tăng theo kích thước file — tránh làm ngập log với file lớn.
    _step("embedding", f"Đang nhúng vector {chunk_total} chunks", chunk_total)

    for i in range(0, len(split_result.chunks), BATCH_SIZE):
        batch_chunks = split_result.chunks[i : i + BATCH_SIZE]
        texts = [chunk.text for chunk in batch_chunks]

        # Nhúng vector nguyên batch (1 phát ăn 100 dòng),
        # loại bỏ cổ chai khi phải gọi HTTP từng chunk một.
        embeddings = embedder.embed_batch(texts)

        for chunk, vector in zip(batch_chunks, embeddings, strict=False):
            point_id = make_point_id(source, chunk.index)
            # Sparse BM25 cho Hybrid Search (thuần Python, không gọi mạng).
            sparse = sparse_encoder.encode_document(chunk.text)
            points.append(
                QdrantPoint(
                    id=point_id,
                    vector=vector,
                    sparse=sparse,
                    payload={
                        "source_file": source,
                        "chunk_index": chunk.index,
                        "chunk_id": point_id,
                        "text": chunk.text,
                        "char_start": chunk.char_start,
                        "char_end": chunk.char_end,
                        "content_hash": identity["content_hash"],
                        "doc_id": doc_id,
                        "file_size_bytes": identity["file_size_bytes"],
                        "ingest_date": ingest_date,
                        "version": version,
                    },
                )
            )

    if not dry_run:
        # Upserter: bước duy nhất bị bỏ qua khi dry_run=True.
        if action == "updated" and old_vector_count:
            qdrant_client.delete_by_source(source)
        qdrant_client.upsert(points)
        _step("indexing", f"Đã ghi {len(points)} điểm vào Qdrant", len(points))

    return {
        "file": source,
        "status": "ok",
        "action": action,
        "chunks_count": len(points),
        "old_vector_count": old_vector_count,
    }
