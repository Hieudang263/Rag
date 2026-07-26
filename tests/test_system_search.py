"""Chuyển đổi từ scripts/test_search.sh sang pytest module."""

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.schemas.search import SearchResultItem


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


@patch("app.api.routes.search.search_documents")
def test_search_documents_endpoint(mock_search_docs, client):
    mock_search_docs.return_value = [
        SearchResultItem(
            source_file="company_policy.pdf",
            doc_id="doc123",
            chunk_id="0",
            score=0.92,
            excerpt="Công ty làm về lĩnh vực phần mềm.",
        )
    ]

    response = client.get(
        "/search", params={"q": "công ty làm về lĩnh vực gì", "top_k": 5}
    )
    assert response.status_code == 200
    data = response.json()
    assert isinstance(data, list)
    assert len(data) == 1
    assert data[0]["source_file"] == "company_policy.pdf"
    assert data[0]["score"] == 0.92
