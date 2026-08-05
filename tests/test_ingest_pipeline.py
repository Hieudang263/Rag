"""
Unit test cho process_document_file: dedup theo content_hash, payload đầy đủ,
và dry_run chỉ bỏ qua bước Upserter (không có side effect lên Qdrant).
"""

from __future__ import annotations

from app.services.ingest_pipeline import process_document_file

IDENTITY_V1 = {
    "content_hash": "hash-v1",
    "original_filename": "doc.txt",
    "file_size_bytes": 42,
    "last_modified": "2026-01-01T00:00:00+00:00",
}
IDENTITY_V2 = {**IDENTITY_V1, "content_hash": "hash-v2"}


class FakeEmbedder:
    def __init__(self):
        self.calls = 0  # tổng số text đã nhúng (cả embed lẻ lẫn embed_batch)
        self.batch_calls = 0  # số lần gọi embed_batch (đo mức gom lô)

    def embed(self, text: str) -> list[float]:
        self.calls += 1
        return [0.1, 0.2, 0.3]

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        self.batch_calls += 1
        self.calls += len(texts)
        return [[0.1, 0.2, 0.3] for _ in texts]


class FakeQdrantClient:
    """In-memory giả lập tối thiểu các method QdrantClient mà pipeline cần."""

    def __init__(
        self,
        existing: dict | None = None,
        existing_count: int = 0,
        content_match: dict | None = None,
    ):
        self._existing = existing
        self._existing_count = existing_count
        # content_match: giả lập find_by_content_hash — dùng để test dedup
        # xuyên nguồn (content_hash trùng ở 1 source_file KHÁC).
        self._content_match = content_match
        self.deleted_sources: list[str] = []
        self.upserted_points: list = []
        self.added_aliases: list[tuple[str, str]] = []  # (content_hash, source)

    def find_by_source(self, source_file: str):
        return self._existing

    def find_by_content_hash(self, content_hash: str):
        return self._content_match

    def add_source_alias(self, content_hash: str, new_source: str) -> None:
        self.added_aliases.append((content_hash, new_source))

    def count_by_source(self, source_file: str) -> int:
        return self._existing_count

    def delete_by_source(self, source_file: str) -> None:
        self.deleted_sources.append(source_file)

    def upsert(self, points) -> None:
        self.upserted_points.extend(points)


COMMON_KWARGS = dict(chunk_size=50, chunk_overlap=10, chunk_strategy="recursive")


def test_new_file_creates_points_with_full_payload():
    embedder = FakeEmbedder()
    qdrant = FakeQdrantClient(existing=None)
    content = "Nội dung đủ dài để tạo ít nhất một chunk cho bài test." * 3

    result = process_document_file(
        source="a.txt",
        content=content,
        identity=IDENTITY_V1,
        embedder=embedder,
        qdrant_client=qdrant,
        **COMMON_KWARGS,
    )

    assert result["status"] == "ok"
    assert result["action"] == "created"
    assert result["chunks_count"] > 0
    assert len(qdrant.upserted_points) == result["chunks_count"]
    assert embedder.calls == result["chunks_count"]

    payload = qdrant.upserted_points[0].payload
    assert payload["source_file"] == "a.txt"
    assert payload["content_hash"] == "hash-v1"
    assert payload["file_size_bytes"] == 42
    assert payload["version"] == 1
    assert "ingest_date" in payload
    assert "doc_id" in payload
    assert payload["chunk_id"] == qdrant.upserted_points[0].id


def test_unchanged_file_is_skipped_as_duplicate_without_embedding():
    embedder = FakeEmbedder()
    qdrant = FakeQdrantClient(
        existing={"content_hash": "hash-v1", "doc_id": "d1", "version": 1}
    )

    result = process_document_file(
        source="a.txt",
        content="conteudo qualquer",
        identity=IDENTITY_V1,
        embedder=embedder,
        qdrant_client=qdrant,
        **COMMON_KWARGS,
    )

    assert result["action"] == "skipped_duplicate"
    assert result["chunks_count"] == 0
    assert embedder.calls == 0
    assert qdrant.upserted_points == []


def test_changed_file_deletes_old_vectors_and_bumps_version():
    embedder = FakeEmbedder()
    qdrant = FakeQdrantClient(
        existing={"content_hash": "hash-v1", "doc_id": "doc-123", "version": 1},
        existing_count=15,
    )
    content = "Nội dung mới đã bị thay đổi hoàn toàn so với bản gốc trước đó." * 3

    result = process_document_file(
        source="a.txt",
        content=content,
        identity=IDENTITY_V2,
        embedder=embedder,
        qdrant_client=qdrant,
        **COMMON_KWARGS,
    )

    assert result["action"] == "updated"
    assert result["old_vector_count"] == 15
    assert qdrant.deleted_sources == ["a.txt"]
    assert qdrant.upserted_points[0].payload["doc_id"] == "doc-123"
    assert qdrant.upserted_points[0].payload["version"] == 2


def test_dry_run_never_writes_to_qdrant_but_still_embeds():
    embedder = FakeEmbedder()
    qdrant = FakeQdrantClient(existing=None)
    content = "Nội dung đủ dài để tạo ít nhất một chunk cho bài test dry-run." * 3

    result = process_document_file(
        source="a.txt",
        content=content,
        identity=IDENTITY_V1,
        embedder=embedder,
        qdrant_client=qdrant,
        dry_run=True,
        **COMMON_KWARGS,
    )

    assert result["action"] == "created"
    assert result["chunks_count"] > 0
    # Embedder vẫn chạy thật (để ước tính chính xác)...
    assert embedder.calls == result["chunks_count"]
    # ...nhưng KHÔNG có side effect nào lên Qdrant.
    assert qdrant.upserted_points == []
    assert qdrant.deleted_sources == []


def test_dry_run_update_case_does_not_delete_old_vectors():
    embedder = FakeEmbedder()
    qdrant = FakeQdrantClient(
        existing={"content_hash": "hash-v1", "doc_id": "doc-123", "version": 1},
        existing_count=15,
    )
    content = "Nội dung mới đã bị thay đổi hoàn toàn, dùng để test dry-run update." * 3

    result = process_document_file(
        source="a.txt",
        content=content,
        identity=IDENTITY_V2,
        embedder=embedder,
        qdrant_client=qdrant,
        dry_run=True,
        **COMMON_KWARGS,
    )

    assert result["action"] == "updated"
    assert result["old_vector_count"] == 15
    assert qdrant.deleted_sources == []
    assert qdrant.upserted_points == []


def test_cross_source_duplicate_skips_embedding_and_adds_alias():
    """Nguồn MỚI (chưa từng ingest) nhưng content_hash trùng 1 source_file KHÁC
    đã có sẵn -> phải skip embed hoàn toàn (tiết kiệm compute Ollama), gắn alias,
    KHÔNG lưu thêm vector nào."""
    embedder = FakeEmbedder()
    qdrant = FakeQdrantClient(
        existing=None,  # "telegram/42/report.pdf" chưa từng ingest
        content_match={"source_file": "gdrive/report.pdf", "source_aliases": []},
    )

    result = process_document_file(
        source="telegram/42/report.pdf",
        content="Nội dung bất kỳ — không quan trọng vì sẽ bị skip trước khi chunk.",
        identity=IDENTITY_V1,
        embedder=embedder,
        qdrant_client=qdrant,
        **COMMON_KWARGS,
    )

    assert result["action"] == "skipped_duplicate_content"
    assert result["chunks_count"] == 0
    # Không được gọi embedder — đây chính là phần tiết kiệm compute, không chỉ storage.
    assert embedder.calls == 0
    assert qdrant.upserted_points == []
    assert qdrant.added_aliases == [
        (IDENTITY_V1["content_hash"], "telegram/42/report.pdf")
    ]


def test_cross_source_duplicate_not_triggered_when_content_matches_own_source():
    """content_match trả về CHÍNH source đang xử lý (không phải nguồn khác) ->
    không phải cross-source dup, phải rơi xuống nhánh tạo mới bình thường."""
    embedder = FakeEmbedder()
    qdrant = FakeQdrantClient(
        existing=None,
        content_match={"source_file": "a.txt", "source_aliases": []},
    )
    content = "Nội dung đủ dài để tạo ít nhất một chunk cho bài test." * 3

    result = process_document_file(
        source="a.txt",
        content=content,
        identity=IDENTITY_V1,
        embedder=embedder,
        qdrant_client=qdrant,
        **COMMON_KWARGS,
    )

    assert result["action"] == "created"
    assert qdrant.added_aliases == []
    assert embedder.calls > 0


def test_dry_run_cross_source_duplicate_does_not_add_alias():
    """dry_run preview: vẫn báo đúng action skipped_duplicate_content để ước
    tính chính xác, nhưng KHÔNG được có side effect (add_source_alias) lên Qdrant."""
    embedder = FakeEmbedder()
    qdrant = FakeQdrantClient(
        existing=None,
        content_match={"source_file": "gdrive/report.pdf", "source_aliases": []},
    )

    result = process_document_file(
        source="telegram/42/report.pdf",
        content="noi dung bat ky",
        identity=IDENTITY_V1,
        embedder=embedder,
        qdrant_client=qdrant,
        dry_run=True,
        **COMMON_KWARGS,
    )

    assert result["action"] == "skipped_duplicate_content"
    assert qdrant.added_aliases == []  # KHÔNG side effect khi dry_run


def test_empty_content_after_chunking_is_skipped():
    embedder = FakeEmbedder()
    qdrant = FakeQdrantClient(existing=None)

    result = process_document_file(
        source="empty.txt",
        content="   ",
        identity=IDENTITY_V1,
        embedder=embedder,
        qdrant_client=qdrant,
        **COMMON_KWARGS,
    )

    assert result["action"] == "skipped_empty"
    assert result["chunks_count"] == 0
    assert embedder.calls == 0


# ---------------------------------------------------------------------------
# on_step — báo tiến độ thật cho dashboard (Chunker → Embedder → Qdrant)
# ---------------------------------------------------------------------------


def test_on_step_emits_chunking_embedding_indexing_in_order():
    """File mới, không dry-run → đúng 3 event, ĐÚNG THỨ TỰ, chunks_count khớp."""
    embedder = FakeEmbedder()
    qdrant = FakeQdrantClient(existing=None)
    content = "Nội dung đủ dài để tạo ít nhất một chunk cho bài test." * 3
    events: list[tuple[str, int]] = []

    result = process_document_file(
        source="a.txt",
        content=content,
        identity=IDENTITY_V1,
        embedder=embedder,
        qdrant_client=qdrant,
        on_step=lambda step, message, chunks_count: events.append((step, chunks_count)),
        **COMMON_KWARGS,
    )

    steps = [s for s, _ in events]
    assert steps == ["chunking", "embedding", "indexing"]
    # chunking/embedding báo trước số chunk SẼ xử lý; indexing báo số điểm THẬT
    # đã ghi — cả hai phải khớp result["chunks_count"] vì không skip/dedup nào.
    assert all(c == result["chunks_count"] for _, c in events)


def test_on_step_not_called_on_dry_run():
    """dry_run=True không ghi Qdrant thật → không được báo bước 'indexing' giả."""
    embedder = FakeEmbedder()
    qdrant = FakeQdrantClient(existing=None)
    content = "Nội dung đủ dài để tạo ít nhất một chunk cho bài test." * 3
    events: list[str] = []

    process_document_file(
        source="a.txt",
        content=content,
        identity=IDENTITY_V1,
        embedder=embedder,
        qdrant_client=qdrant,
        dry_run=True,
        on_step=lambda step, message, chunks_count: events.append(step),
        **COMMON_KWARGS,
    )

    # chunking/embedding vẫn xảy ra thật (dry-run vẫn embed để estimate), nhưng
    # 'indexing' — bước ghi Qdrant — không được phát vì không hề ghi.
    assert events == ["chunking", "embedding"]


def test_on_step_not_called_when_skipped_duplicate():
    """File trùng hệt (skipped_duplicate) → return sớm trước cả chunking, không
    event nào được phát."""
    embedder = FakeEmbedder()
    qdrant = FakeQdrantClient(existing={"content_hash": "hash-v1", "doc_id": "d1"})
    events: list[str] = []

    result = process_document_file(
        source="a.txt",
        content="bất kỳ",
        identity=IDENTITY_V1,
        embedder=embedder,
        qdrant_client=qdrant,
        on_step=lambda step, message, chunks_count: events.append(step),
        **COMMON_KWARGS,
    )

    assert result["action"] == "skipped_duplicate"
    assert events == []


def test_on_step_none_is_default_and_safe():
    """Không truyền on_step (mặc định None, dùng cho preview API) → không lỗi."""
    embedder = FakeEmbedder()
    qdrant = FakeQdrantClient(existing=None)
    content = "Nội dung đủ dài để tạo ít nhất một chunk cho bài test." * 3

    result = process_document_file(
        source="a.txt",
        content=content,
        identity=IDENTITY_V1,
        embedder=embedder,
        qdrant_client=qdrant,
        **COMMON_KWARGS,
    )

    assert result["status"] == "ok"


def test_on_step_exception_does_not_break_ingest():
    """Callback báo tiến độ tự lỗi (vd Redis publish sập) KHÔNG được làm hỏng
    luồng ingest chính — best-effort."""
    embedder = FakeEmbedder()
    qdrant = FakeQdrantClient(existing=None)
    content = "Nội dung đủ dài để tạo ít nhất một chunk cho bài test." * 3

    def _boom(step: str, message: str, chunks_count: int) -> None:
        raise RuntimeError("Redis sập")

    result = process_document_file(
        source="a.txt",
        content=content,
        identity=IDENTITY_V1,
        embedder=embedder,
        qdrant_client=qdrant,
        on_step=_boom,
        **COMMON_KWARGS,
    )

    assert result["status"] == "ok"
    assert len(qdrant.upserted_points) == result["chunks_count"]
