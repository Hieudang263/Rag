"""
Unit test cho search_controller.search_documents: format chuẩn, excerpt <=200
ký tự lấy từ text gốc, sort theo score giảm dần, và envelope status
(ok / empty_corpus / no_match) thay vì trả list rỗng im lặng như nhau.
"""

from __future__ import annotations

from unittest.mock import patch

from app.controllers.search_controller import search_documents
from app.schemas.search import MAX_EXCERPT_CHARS, SearchStatus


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
    mock_client_cls.return_value.count_points.return_value = 2
    mock_client_cls.return_value.count_unique_documents.return_value = 1
    # Qdrant trả dense đã sắp giảm dần theo cosine; sparse rỗng → RRF giữ nguyên
    # thứ tự dense, score = cosine.
    hits = [
        _hit("c2", 0.9, "another chunk"),
        _hit("c1", 0.5, "short text"),
    ]
    mock_client_cls.return_value.search_dense.return_value = hits
    mock_client_cls.return_value.search_sparse.return_value = []

    response = search_documents(query="hello", top_k=5)

    assert response.status == SearchStatus.OK
    assert response.total == 2
    assert response.total_documents == 1
    assert [r.chunk_id for r in response.results] == ["c2", "c1"]
    assert [r.score for r in response.results] == [0.9, 0.5]
    for r in response.results:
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
    mock_client_cls.return_value.count_points.return_value = 1
    mock_client_cls.return_value.count_unique_documents.return_value = 1
    long_text = "x" * (MAX_EXCERPT_CHARS + 100)
    mock_client_cls.return_value.search_dense.return_value = [
        _hit("c1", 0.7, long_text)
    ]
    mock_client_cls.return_value.search_sparse.return_value = []

    response = search_documents(query="hello", top_k=5)

    assert response.status == SearchStatus.OK
    assert len(response.results) == 1
    assert response.results[0].excerpt == "x" * MAX_EXCERPT_CHARS
    assert len(response.results[0].excerpt) <= MAX_EXCERPT_CHARS


@patch("app.controllers.search_controller.QdrantClient")
def test_empty_corpus_returns_empty_corpus_status_without_embedding(
    mock_client_cls,
):
    """Collection chưa có điểm nào → trả status=empty_corpus, KHÔNG gọi embedder
    (tránh phí một lượt embed vô ích khi chắc chắn chưa có gì để tìm)."""
    mock_client_cls.return_value.count_points.return_value = 0

    with patch("app.controllers.search_controller.OllamaEmbedder") as mock_embedder_cls:
        response = search_documents(query="hello", top_k=5)
        mock_embedder_cls.assert_not_called()

    assert response.status == SearchStatus.EMPTY_CORPUS
    assert response.total == 0
    assert response.total_documents == 0
    assert response.results == []
    assert response.message


@patch("app.controllers.search_controller.QdrantClient")
@patch("app.controllers.search_controller.OllamaEmbedder")
def test_no_match_when_corpus_has_data_but_no_hits(mock_embedder_cls, mock_client_cls):
    """Có dữ liệu (count_points > 0) nhưng truy vấn không khớp chunk nào →
    status=no_match, khác hẳn empty_corpus dù cả hai đều results=[]."""
    mock_embedder_cls.return_value.embed.return_value = [0.1]
    mock_client_cls.return_value.count_points.return_value = 10
    mock_client_cls.return_value.count_unique_documents.return_value = 3
    mock_client_cls.return_value.search_dense.return_value = []
    mock_client_cls.return_value.search_sparse.return_value = []

    response = search_documents(query="truy vấn vô nghĩa", top_k=5)

    assert response.status == SearchStatus.NO_MATCH
    assert response.total == 0
    assert response.total_documents == 3
    assert response.results == []
    assert response.message
