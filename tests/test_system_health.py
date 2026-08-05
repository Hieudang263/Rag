"""Chuyển đổi từ scripts/test_health.sh và scripts/test_metrics.sh sang pytest

module.
"""

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.controllers.health_controller import get_readiness
from app.core.config_redact import SENSITIVE_KEYS
from app.main import app
from app.services import health_monitor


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


# ── Mục F đề bài: GET /config/effective, và /ready không được lộ secret ─────


def test_config_effective_endpoint_redacts_secrets(client):
    response = client.get("/config/effective")
    assert response.status_code == 200
    data = response.json()
    # Dict phẳng, khớp field-cho-field với Settings — không bọc trong "groups".
    assert isinstance(data, dict)
    assert "chunk_size" in data
    for key in SENSITIVE_KEYS:
        assert key in data
        assert data[key] in ("•••• (đã đặt)", "(chưa đặt)")


@patch("app.controllers.health_controller.check_qdrant_ready")
@patch("app.controllers.health_controller.probe_http")
def test_readiness_redacts_secrets_in_config(mock_probe_http, mock_qdrant_ready):
    mock_qdrant_ready.return_value = (True, "ok", 1.0)
    mock_probe_http.return_value = (
        True,
        "ok",
        1.0,
        '{"models": [{"name": "qwen2.5:3b-instruct"}, {"name": "nomic-embed-text"}]}',
    )
    payload = get_readiness()
    assert payload["status"] == "ok"
    assert payload["checks"]["model"]["ok"] is True
    for key in SENSITIVE_KEYS:
        value = payload["config"][key]
        assert value in ("•••• (đã đặt)", "(chưa đặt)")


@patch("app.controllers.health_controller.check_qdrant_ready")
@patch("app.controllers.health_controller.probe_http")
def test_readiness_reports_missing_collection(mock_probe_http, mock_qdrant_ready):
    """Đúng đề bài: '/ready' phải phân biệt 'Qdrant sống' với 'collection đã
    tồn tại' — trước đây chỉ check /healthz nên báo 'ok' giả lúc chưa ingest
    lần nào."""
    mock_qdrant_ready.return_value = (False, "collection 'documents' chưa tồn tại", 1.0)
    mock_probe_http.return_value = (True, "ok", 1.0, '{"models": []}')
    payload = get_readiness()
    assert payload["status"] == "degraded"
    assert payload["checks"]["qdrant"]["ok"] is False
    assert "chưa tồn tại" in payload["checks"]["qdrant"]["message"]


@patch("app.services.health_monitor._probe_tcp")
@patch("app.services.health_monitor._probe_redis")
@patch("app.services.health_monitor.probe_http")
def test_probe_all_includes_model_check(mock_probe_http, mock_redis, mock_tcp):
    """Check 'model' (LLM+Embed) trước đây CHỈ có ở /ready — phải có mặt
    trong vòng probe liên tục nuôi dashboard/WS, không chỉ Swagger."""
    mock_probe_http.side_effect = [
        (True, "ok", 1.0, None),  # qdrant /healthz (qua _probe_http wrapper)
        (
            True,
            "ok",
            1.0,
            '{"models": [{"name": "qwen2.5:3b-instruct"}, {"name": "nomic-embed-text"}]}',
        ),  # ollama /api/tags (có body)
    ]
    mock_redis.return_value = (True, "ok", 0.1)
    mock_tcp.return_value = (True, "ok", 0.3)

    snapshot = health_monitor.probe_all()
    ids = {s["id"] for s in snapshot["services"]}
    assert "model" in ids
    model = next(s for s in snapshot["services"] if s["id"] == "model")
    assert model["ok"] is True
    assert "corpus_version" in snapshot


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
