"""Chuyển đổi từ scripts/test_search.sh sang pytest module."""

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.schemas.search import SearchResponse, SearchResultItem, SearchStatus


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


@patch("app.api.routes.search.search_documents")
def test_search_documents_endpoint(mock_search_docs, client):
    mock_search_docs.return_value = SearchResponse(
        status=SearchStatus.OK,
        total=1,
        total_documents=1,
        results=[
            SearchResultItem(
                source_file="company_policy.pdf",
                doc_id="doc123",
                chunk_id="0",
                score=0.92,
                excerpt="Công ty làm về lĩnh vực phần mềm.",
            )
        ],
    )

    response = client.get(
        "/search", params={"q": "công ty làm về lĩnh vực gì", "top_k": 5}
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["total"] == 1
    assert len(data["results"]) == 1
    assert data["results"][0]["source_file"] == "company_policy.pdf"
    assert data["results"][0]["score"] == 0.92


@patch("app.api.routes.search.search_documents")
def test_search_documents_endpoint_empty_corpus(mock_search_docs, client):
    """Qdrant chưa có dữ liệu → API trả HTTP 200 kèm status=empty_corpus và
    message rõ ràng, không phải mảng rỗng im lặng."""
    mock_search_docs.return_value = SearchResponse(
        status=SearchStatus.EMPTY_CORPUS,
        message="Chưa có dữ liệu nào được index. Hãy tải tài liệu lên trước.",
        total=0,
        total_documents=0,
        results=[],
    )

    response = client.get("/search", params={"q": "bất kỳ câu hỏi nào"})
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "empty_corpus"
    assert data["results"] == []
    assert data["message"]
