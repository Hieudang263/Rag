"""Chuyển đổi từ scripts/test_health.sh và scripts/test_metrics.sh sang pytest

module.
"""

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


def test_health_endpoint(client):
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] in ("ok", "degraded")


@patch("app.api.routes.health.get_readiness")
def test_ready_endpoint_ok(mock_readiness, client):
    mock_readiness.return_value = {"status": "ok", "qdrant": "ok", "ollama": "ok"}
    response = client.get("/ready")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


@patch("app.api.routes.health.get_readiness")
def test_ready_endpoint_unavailable(mock_readiness, client):
    mock_readiness.return_value = {"status": "degraded", "qdrant": "error"}
    response = client.get("/ready")
    assert response.status_code == 503


def test_metrics_basic_endpoint(client):
    response = client.get("/metrics/basic")
    assert response.status_code == 200
    data = response.json()
    assert "error_rate" in data
    assert "total_requests" in data
    assert "total_documents" in data


@patch("app.controllers.metrics_controller.QdrantClient")
def test_metrics_basic_total_documents_counts_unique_files(mock_qdrant_cls, client):
    """total_documents = số FILE duy nhất (get_all_sources, đã gộp alias) —
    KHÁC vectors_count (số chunk). Bug đã sửa: dashboard từng đếm nhầm theo số
    lượt job ingest thay vì số file thật trong Qdrant."""
    mock_qdrant_cls.return_value.get_all_sources.return_value = {
        "gdrive/a.pdf",
        "email/b.pdf",
        "manual/c.md",
    }
    mock_qdrant_cls.return_value.count_unique_documents.return_value = 3
    mock_qdrant_cls.return_value.count_points.return_value = 999

    response = client.get("/metrics/basic")
    assert response.status_code == 200
    data = response.json()
    assert data["total_documents"] == 3
    assert data["vectors_count"] == 999
