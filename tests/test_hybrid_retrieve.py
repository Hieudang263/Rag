"""
Unit test cho Hybrid Search: sparse encoder (BM25), RRF fusion, và hybrid_retrieve.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from app.services.rank_fusion import reciprocal_rank_fusion
from app.services.retriever import hybrid_retrieve
from app.services.sparse_encoder import SparseEncoder, _token_to_index, _tokenize

# ── Sparse encoder ───────────────────────────────────────────────────────────


def test_tokenize_nfc_lowercase_and_minlen():
    toks = _tokenize("Hệ THỐNG a, b1 test-case")
    # 'a' bị bỏ (1 ký tự); giữ token >= 2 ký tự, đã hạ chữ thường
    assert "hệ" in toks and "thống" in toks and "b1" in toks
    assert "a" not in toks


def test_token_index_deterministic_and_uint32():
    i1 = _token_to_index("folder")
    i2 = _token_to_index("folder")
    assert i1 == i2
    assert 0 <= i1 <= 0x7FFFFFFF


def test_encode_document_and_query_shapes():
    enc = SparseEncoder()
    doc = enc.encode_document("folder lock ngăn user gửi nhiều request folder")
    assert set(doc.keys()) == {"indices", "values"}
    assert len(doc["indices"]) == len(doc["values"]) > 0
    # 'folder' xuất hiện 2 lần → value BM25 của nó phải > 0
    idx_folder = _token_to_index("folder")
    assert idx_folder in doc["indices"]

    q = enc.encode_query("folder lock")
    assert all(v == 1.0 for v in q["values"])  # query = presence


def test_encode_empty_returns_none():
    enc = SparseEncoder()
    assert enc.encode_document("   ") is None
    assert enc.encode_query("") is None


# ── RRF ──────────────────────────────────────────────────────────────────────


def test_rrf_prefers_doc_ranked_high_in_both_lists():
    fused = reciprocal_rank_fusion([["a", "b", "c"], ["b", "a", "d"]], k=60)
    ranked = [doc for doc, _ in fused]
    # 'b' (rank0 + rank... ) và 'a' đứng đầu; 'c','d' chỉ 1 list nên xếp sau
    assert ranked[0] in {"a", "b"}
    assert set(ranked[:2]) == {"a", "b"}
    assert "c" in ranked and "d" in ranked


def test_rrf_single_list_preserves_order():
    fused = reciprocal_rank_fusion([["x", "y", "z"]], k=60)
    assert [d for d, _ in fused] == ["x", "y", "z"]


# ── hybrid_retrieve ──────────────────────────────────────────────────────────


def _hit(id_, score, text="nội dung"):
    return {
        "id": id_,
        "score": score,
        "payload": {"doc_id": "d1", "source_file": "f.txt", "text": text},
    }


@patch("app.services.retriever.settings")
def test_hybrid_retrieve_fuses_dense_and_sparse(mock_settings):
    mock_settings.hybrid_enabled = True
    mock_settings.hybrid_prefetch_limit = 10
    mock_settings.rrf_k = 60

    client = MagicMock()
    # dense xếp: A, B ; sparse xếp: B, C  → RRF: B đứng đầu (có mặt cả 2)
    client.search_dense.return_value = [_hit("A", 0.9), _hit("B", 0.7)]
    client.search_sparse.return_value = [_hit("B", 5.0), _hit("C", 3.0)]

    embedder = MagicMock()
    embedder.embed.return_value = [0.1, 0.2]
    encoder = MagicMock()
    encoder.encode_query.return_value = {"indices": [1], "values": [1.0]}

    results = hybrid_retrieve(client, embedder, encoder, "câu hỏi", top_k=3)

    ids = [r.chunk_id for r in results]
    assert ids[0] == "B"  # RRF ưu tiên doc có mặt ở cả 2 nhánh
    assert set(ids) == {"A", "B", "C"}
    # score = cosine từ nhánh dense (C chỉ ở sparse → cosine 0.0)
    by_id = {r.chunk_id: r for r in results}
    assert by_id["A"].score == 0.9
    assert by_id["C"].score == 0.0
    # rrf_score lưu trong metadata để xếp hạng
    assert by_id["B"].metadata["rrf_score"] > by_id["A"].metadata["rrf_score"]
    # query dùng is_query=True (đúng prefix nomic search_query)
    embedder.embed.assert_called_once_with("câu hỏi", is_query=True)


@patch("app.services.retriever.settings")
def test_hybrid_retrieve_dense_only_when_disabled(mock_settings):
    mock_settings.hybrid_enabled = False

    client = MagicMock()
    client.search_dense.return_value = [_hit("A", 0.9)]
    embedder = MagicMock()
    embedder.embed.return_value = [0.1]
    encoder = MagicMock()

    results = hybrid_retrieve(client, embedder, encoder, "q", top_k=5)

    assert [r.chunk_id for r in results] == ["A"]
    client.search_sparse.assert_not_called()  # tắt hybrid → không đụng sparse
    encoder.encode_query.assert_not_called()
