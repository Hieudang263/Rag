"""
Unit test cho search_controller.search_documents: format chuẩn, excerpt <=200
ký tự lấy từ text gốc, sort theo score giảm dần.
"""

from __future__ import annotations

from unittest.mock import patch

from app.controllers.search_controller import search_documents
from app.schemas.search import MAX_EXCERPT_CHARS


def _hit(id_, score, text, **payload_extra):
    payload = {
        "doc_id": "doc-1",
        "source_file": "a.txt",
        "text": text,
        "version": 2,
        "ingest_date": "2026-01-01T00:00:00+00:00",
        **payload_extra,
    }
    return {"id": id_, "score": score, "payload": payload}


@patch("app.controllers.search_controller.QdrantClient")
@patch("app.controllers.search_controller.OllamaEmbedder")
def test_search_documents_formats_and_sorts_results(mock_embedder_cls, mock_client_cls):
    mock_embedder_cls.return_value.embed.return_value = [0.1, 0.2]
    # Qdrant trả dense đã sắp giảm dần theo cosine; sparse rỗng → RRF giữ nguyên
    # thứ tự dense, score = cosine.
    hits = [
        _hit("c2", 0.9, "another chunk"),
        _hit("c1", 0.5, "short text"),
    ]
    mock_client_cls.return_value.search_dense.return_value = hits
    mock_client_cls.return_value.search_sparse.return_value = []

    results = search_documents(query="hello", top_k=5)

    assert [r.chunk_id for r in results] == ["c2", "c1"]
    assert [r.score for r in results] == [0.9, 0.5]
    for r in results:
        assert r.doc_id == "doc-1"
        assert r.source_file == "a.txt"
        assert r.metadata["version"] == 2
        assert r.metadata["ingest_date"] == "2026-01-01T00:00:00+00:00"


@patch("app.controllers.search_controller.QdrantClient")
@patch("app.controllers.search_controller.OllamaEmbedder")
def test_excerpt_is_original_text_truncated_to_max_chars(
    mock_embedder_cls, mock_client_cls
):
    mock_embedder_cls.return_value.embed.return_value = [0.1]
    long_text = "x" * (MAX_EXCERPT_CHARS + 100)
    mock_client_cls.return_value.search_dense.return_value = [
        _hit("c1", 0.7, long_text)
    ]
    mock_client_cls.return_value.search_sparse.return_value = []

    results = search_documents(query="hello", top_k=5)

    assert len(results) == 1
    assert results[0].excerpt == "x" * MAX_EXCERPT_CHARS
    assert len(results[0].excerpt) <= MAX_EXCERPT_CHARS


@patch("app.controllers.search_controller.QdrantClient")
@patch("app.controllers.search_controller.OllamaEmbedder")
def test_empty_index_returns_empty_list(mock_embedder_cls, mock_client_cls):
    mock_embedder_cls.return_value.embed.return_value = [0.1]
    mock_client_cls.return_value.search_dense.return_value = []
    mock_client_cls.return_value.search_sparse.return_value = []

    assert search_documents(query="hello", top_k=5) == []
