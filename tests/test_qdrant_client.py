"""
Unit test cho QdrantClient: find_by_source / count_by_source / delete_by_source /
search / upsert (batch nội bộ). Mock ở tầng ``urlopen`` để không cần Qdrant thật.
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

import pytest

from app.clients.qdrant_client import QdrantClient, QdrantPoint, make_doc_id


def _fake_response(payload: dict):
    """Trả context-manager giả lập object trả về bởi urlopen()."""
    mock_resp = MagicMock()
    mock_resp.read.return_value = json.dumps(payload).encode()
    mock_resp.__enter__.return_value = mock_resp
    mock_resp.__exit__.return_value = False
    return mock_resp


@pytest.fixture
def client():
    return QdrantClient()


def test_make_doc_id_is_deterministic_and_stable_per_source():
    assert make_doc_id("a.txt") == make_doc_id("a.txt")
    assert make_doc_id("a.txt") != make_doc_id("b.txt")


@patch("app.clients.qdrant_client.urlopen")
def test_find_by_source_returns_payload_when_point_exists(mock_urlopen, client):
    mock_urlopen.return_value = _fake_response(
        {"result": {"points": [{"id": "x", "payload": {"content_hash": "abc"}}]}}
    )
    result = client.find_by_source("doc.txt")
    assert result == {"content_hash": "abc"}


@patch("app.clients.qdrant_client.urlopen")
def test_find_by_source_returns_none_when_no_point(mock_urlopen, client):
    mock_urlopen.return_value = _fake_response({"result": {"points": []}})
    assert client.find_by_source("missing.txt") is None


@patch("app.clients.qdrant_client.urlopen")
def test_find_by_source_returns_none_when_collection_missing(mock_urlopen, client):
    mock_urlopen.side_effect = HTTPError("url", 404, "not found", None, None)
    assert client.find_by_source("doc.txt") is None


@patch("app.clients.qdrant_client.urlopen")
def test_count_by_source_returns_count(mock_urlopen, client):
    mock_urlopen.return_value = _fake_response({"result": {"count": 7}})
    assert client.count_by_source("doc.txt") == 7


@patch("app.clients.qdrant_client.urlopen")
def test_count_by_source_returns_zero_when_collection_missing(mock_urlopen, client):
    mock_urlopen.side_effect = HTTPError("url", 404, "not found", None, None)
    assert client.count_by_source("doc.txt") == 0


@patch("app.clients.qdrant_client.urlopen")
def test_delete_by_source_calls_delete_endpoint(mock_urlopen, client):
    mock_urlopen.return_value = _fake_response({"result": {}})
    client.delete_by_source("doc.txt")

    request_obj = mock_urlopen.call_args[0][0]
    assert "/points/delete" in request_obj.full_url
    body = json.loads(request_obj.data.decode())
    assert body["filter"]["must"][0]["key"] == "source_file"
    assert body["filter"]["must"][0]["match"]["value"] == "doc.txt"


@patch("app.clients.qdrant_client.urlopen")
def test_search_returns_result_list(mock_urlopen, client):
    # Query API trả về {"result": {"points": [...]}}
    hits = [{"id": "1", "score": 0.9, "payload": {"text": "hello"}}]
    mock_urlopen.return_value = _fake_response({"result": {"points": hits}})
    assert client.search([0.1, 0.2], top_k=5) == hits


@patch("app.clients.qdrant_client.urlopen")
def test_search_sparse_skips_empty_vector(mock_urlopen, client):
    # Sparse rỗng → không gọi Qdrant, trả [] ngay
    assert client.search_sparse({"indices": [], "values": []}, top_k=5) == []
    mock_urlopen.assert_not_called()


@patch("app.clients.qdrant_client.urlopen")
def test_upsert_uses_named_vectors_with_sparse(mock_urlopen, client):
    mock_urlopen.return_value = _fake_response({"result": {}})
    pt = QdrantPoint(
        id="p1",
        vector=[0.1, 0.2],
        sparse={"indices": [3, 7], "values": [1.0, 2.0]},
        payload={"text": "x"},
    )
    client.upsert([pt])
    body = json.loads(mock_urlopen.call_args[0][0].data.decode())
    vec = body["points"][0]["vector"]
    assert vec["dense"] == [0.1, 0.2]
    assert vec["bm25"] == {"indices": [3, 7], "values": [1.0, 2.0]}


@patch("app.clients.qdrant_client.urlopen")
def test_search_returns_empty_list_when_collection_missing(mock_urlopen, client):
    mock_urlopen.side_effect = HTTPError("url", 404, "not found", None, None)
    assert client.search([0.1], top_k=5) == []


@patch("app.clients.qdrant_client.urlopen")
def test_upsert_splits_into_batches(mock_urlopen, client):
    mock_urlopen.return_value = _fake_response({"result": {}})
    points = [QdrantPoint(id=str(i), vector=[0.0], payload={}) for i in range(120)]
    client.upsert(points)

    # 120 điểm / batch 50 -> 3 lần gọi PUT (50, 50, 20)
    assert mock_urlopen.call_count == 3
    sizes = []
    for call in mock_urlopen.call_args_list:
        body = json.loads(call[0][0].data.decode())
        sizes.append(len(body["points"]))
    assert sizes == [50, 50, 20]


@patch("app.clients.qdrant_client.urlopen")
def test_upsert_noop_on_empty_list(mock_urlopen, client):
    client.upsert([])
    mock_urlopen.assert_not_called()
