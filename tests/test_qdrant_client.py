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
def test_delete_by_source_deletes_when_no_alias_owner(mock_urlopen, client):
    """source_file là primary, KHÔNG có alias nào -> xóa vector thật (hành vi
    cũ, dùng khi không còn ai khác tham chiếu tới nội dung này)."""
    mock_urlopen.side_effect = [
        # 1. find_by_source: primary tồn tại, source_aliases rỗng
        _fake_response(
            {
                "result": {
                    "points": [
                        {
                            "id": "x",
                            "payload": {"content_hash": "abc", "source_aliases": []},
                        }
                    ]
                }
            }
        ),
        # 2. delete thật
        _fake_response({"result": {}}),
    ]
    client.delete_by_source("doc.txt")

    delete_call = mock_urlopen.call_args_list[1][0][0]
    assert "/points/delete" in delete_call.full_url
    body = json.loads(delete_call.data.decode())
    assert body["filter"]["must"][0]["key"] == "source_file"
    assert body["filter"]["must"][0]["match"]["value"] == "doc.txt"


@patch("app.clients.qdrant_client.urlopen")
def test_delete_by_source_promotes_alias_when_others_still_own_it(mock_urlopen, client):
    """source_file là primary NHƯNG còn alias khác -> promote alias đầu tiên
    lên làm primary mới, KHÔNG được gọi endpoint xóa (nội dung còn chủ khác)."""
    mock_urlopen.side_effect = [
        _fake_response(
            {
                "result": {
                    "points": [
                        {
                            "id": "x",
                            "payload": {
                                "content_hash": "abc",
                                "source_aliases": [
                                    "gdrive/report.pdf",
                                    "email/1/r.pdf",
                                ],
                            },
                        }
                    ]
                }
            }
        ),
        _fake_response({"result": {}}),  # payload update
    ]
    client.delete_by_source("telegram/42/report.pdf")

    update_call = mock_urlopen.call_args_list[1][0][0]
    assert "/points/payload" in update_call.full_url
    body = json.loads(update_call.data.decode())
    assert body["payload"]["source_file"] == "gdrive/report.pdf"
    assert body["payload"]["source_aliases"] == ["email/1/r.pdf"]
    assert body["filter"]["must"][0]["key"] == "source_file"
    assert body["filter"]["must"][0]["match"]["value"] == "telegram/42/report.pdf"
    # Không có lời gọi nào tới endpoint xóa.
    assert not any(
        "/points/delete" in c[0][0].full_url for c in mock_urlopen.call_args_list
    )


@patch("app.clients.qdrant_client.urlopen")
def test_delete_by_source_removes_alias_without_touching_vectors(mock_urlopen, client):
    """source_file chỉ là 1 ALIAS (không phải primary) -> chỉ gỡ tên khỏi danh
    sách alias, KHÔNG đụng gì tới vector/primary."""
    mock_urlopen.side_effect = [
        _fake_response(
            {"result": {"points": []}}
        ),  # find_by_source: không phải primary
        _fake_response(
            {
                "result": {
                    "points": [
                        {
                            "id": "y",
                            "payload": {
                                "source_file": "gdrive/report.pdf",
                                "source_aliases": [
                                    "telegram/42/report.pdf",
                                    "email/1/r.pdf",
                                ],
                            },
                        }
                    ]
                }
            }
        ),
        _fake_response({"result": {}}),  # payload update
    ]
    client.delete_by_source("telegram/42/report.pdf")

    update_call = mock_urlopen.call_args_list[2][0][0]
    assert "/points/payload" in update_call.full_url
    body = json.loads(update_call.data.decode())
    assert body["payload"]["source_aliases"] == ["email/1/r.pdf"]
    assert "source_file" not in body["payload"]  # primary không đổi
    assert not any(
        "/points/delete" in c[0][0].full_url for c in mock_urlopen.call_args_list
    )


@patch("app.clients.qdrant_client.urlopen")
def test_delete_by_source_noop_when_never_indexed(mock_urlopen, client):
    """source chưa từng được index dưới bất kỳ dạng nào (primary hay alias) ->
    no-op, idempotent, không gọi delete/update nào cả."""
    mock_urlopen.side_effect = [
        _fake_response({"result": {"points": []}}),  # find_by_source: none
        _fake_response({"result": {"points": []}}),  # alias scroll: none
    ]
    client.delete_by_source("khong_ton_tai.pdf")

    assert mock_urlopen.call_count == 2
    assert not any(
        "/points/delete" in c[0][0].full_url or "/points/payload" in c[0][0].full_url
        for c in mock_urlopen.call_args_list
    )


# ── find_by_content_hash / add_source_alias ─────────────────────────────────


@patch("app.clients.qdrant_client.urlopen")
def test_find_by_content_hash_returns_payload(mock_urlopen, client):
    mock_urlopen.return_value = _fake_response(
        {"result": {"points": [{"id": "x", "payload": {"source_file": "a.txt"}}]}}
    )
    result = client.find_by_content_hash("hash-abc")
    assert result == {"source_file": "a.txt"}
    request_obj = mock_urlopen.call_args[0][0]
    body = json.loads(request_obj.data.decode())
    assert body["filter"]["must"][0]["key"] == "content_hash"
    assert body["filter"]["must"][0]["match"]["value"] == "hash-abc"


@patch("app.clients.qdrant_client.urlopen")
def test_find_by_content_hash_returns_none_when_no_match(mock_urlopen, client):
    mock_urlopen.return_value = _fake_response({"result": {"points": []}})
    assert client.find_by_content_hash("hash-abc") is None


@patch("app.clients.qdrant_client.urlopen")
def test_add_source_alias_appends_to_existing_list(mock_urlopen, client):
    mock_urlopen.side_effect = [
        _fake_response(
            {
                "result": {
                    "points": [
                        {
                            "id": "x",
                            "payload": {
                                "source_file": "gdrive/report.pdf",
                                "source_aliases": ["email/1/r.pdf"],
                            },
                        }
                    ]
                }
            }
        ),
        _fake_response({"result": {}}),
    ]
    client.add_source_alias("hash-abc", "telegram/42/report.pdf")

    update_call = mock_urlopen.call_args_list[1][0][0]
    assert "/points/payload" in update_call.full_url
    body = json.loads(update_call.data.decode())
    assert body["payload"]["source_aliases"] == [
        "email/1/r.pdf",
        "telegram/42/report.pdf",
    ]
    assert body["filter"]["must"][0]["key"] == "content_hash"


@patch("app.clients.qdrant_client.urlopen")
def test_add_source_alias_noop_when_already_primary(mock_urlopen, client):
    mock_urlopen.return_value = _fake_response(
        {
            "result": {
                "points": [
                    {
                        "id": "x",
                        "payload": {"source_file": "a.txt", "source_aliases": []},
                    }
                ]
            }
        }
    )
    client.add_source_alias("hash-abc", "a.txt")
    assert mock_urlopen.call_count == 1  # chỉ find_by_content_hash, không update


@patch("app.clients.qdrant_client.urlopen")
def test_add_source_alias_noop_when_no_content_match(mock_urlopen, client):
    mock_urlopen.return_value = _fake_response({"result": {"points": []}})
    client.add_source_alias("hash-abc", "telegram/42/report.pdf")
    assert mock_urlopen.call_count == 1


# ── get_all_sources bao gồm cả alias ─────────────────────────────────────────


@patch("app.clients.qdrant_client.urlopen")
def test_get_all_sources_includes_aliases(mock_urlopen, client):
    mock_urlopen.return_value = _fake_response(
        {
            "result": {
                "points": [
                    {
                        "payload": {
                            "source_file": "gdrive/report.pdf",
                            "source_aliases": [
                                "telegram/42/report.pdf",
                                "email/1/r.pdf",
                            ],
                        }
                    }
                ],
                "next_page_offset": None,
            }
        }
    )
    sources = client.get_all_sources()
    assert sources == {
        "gdrive/report.pdf",
        "telegram/42/report.pdf",
        "email/1/r.pdf",
    }


@patch("app.clients.qdrant_client.urlopen")
def test_get_all_sources_filters_aliases_by_prefix(mock_urlopen, client):
    mock_urlopen.return_value = _fake_response(
        {
            "result": {
                "points": [
                    {
                        "payload": {
                            "source_file": "gdrive/report.pdf",
                            "source_aliases": ["telegram/42/report.pdf"],
                        }
                    }
                ],
                "next_page_offset": None,
            }
        }
    )
    # Đây chính là chỗ sửa vòng lặp self-healing: prefix="gdrive/" phải KHÔNG
    # thấy source_file (không khớp prefix) nhưng vẫn không thấy alias telegram/.
    assert client.get_all_sources(prefix="telegram/") == {"telegram/42/report.pdf"}
    assert client.get_all_sources(prefix="gdrive/") == {"gdrive/report.pdf"}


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
