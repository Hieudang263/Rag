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
