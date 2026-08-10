"""
Unit test cho Pluggable Reranker (Strategy Pattern) — phủ 100% strategies.

fastembed & cohere được lazy-import bên trong class nên ta inject module giả
qua ``sys.modules`` để test mà không cần cài thư viện thật.
"""

from __future__ import annotations

import dataclasses
import sys
import types
from unittest.mock import MagicMock, patch

import pytest

from app.core.config import settings
from app.services.reranker import (
    BaseReranker,
    CohereReranker,
    NullReranker,
    RerankerFactory,
    apply_rerank,
    get_reranker,
)


def _chunks(*texts: str) -> list[dict]:
    return [{"text": t, "chunk_id": t} for t in texts]


# ── NullReranker ─────────────────────────────────────────────────────────────


def test_null_reranker_keeps_order_and_cuts_top_k():
    r = NullReranker()
    out = r.rerank("q", _chunks("a", "b", "c"), top_k=2)
    assert [c["text"] for c in out] == ["a", "b"]


def test_null_reranker_empty():
    assert NullReranker().rerank("q", [], top_k=5) == []


# ── ONNXReranker (fastembed giả) ─────────────────────────────────────────────


def _fake_fastembed(scores: list[float]):
    """Inject fastembed.rerank.cross_encoder.TextCrossEncoder giả."""
    encoder = MagicMock()
    encoder.rerank.return_value = scores
    cross_mod = types.ModuleType("fastembed.rerank.cross_encoder")
    cross_mod.TextCrossEncoder = MagicMock(return_value=encoder)
    return {
        "fastembed": types.ModuleType("fastembed"),
        "fastembed.rerank": types.ModuleType("fastembed.rerank"),
        "fastembed.rerank.cross_encoder": cross_mod,
    }


def test_onnx_reranker_reorders_by_cross_encoder_score():
    from app.services.reranker import ONNXReranker

    with patch.dict(sys.modules, _fake_fastembed([0.1, 0.9, 0.5])):
        r = ONNXReranker(model_name="dummy")
        out = r.rerank("q", _chunks("a", "b", "c"), top_k=2)

    assert [c["text"] for c in out] == ["b", "c"]  # điểm 0.9, 0.5
    assert out[0]["rerank_score"] == 0.9


def test_onnx_reranker_empty_chunks():
    from app.services.reranker import ONNXReranker

    with patch.dict(sys.modules, _fake_fastembed([])):
        r = ONNXReranker(model_name="dummy")
        assert r.rerank("q", [], top_k=5) == []


# ── CohereReranker (cohere giả) ──────────────────────────────────────────────


def _fake_cohere(result_items):
    client = MagicMock()
    client.rerank.return_value = MagicMock(results=result_items)
    mod = types.ModuleType("cohere")
    mod.ClientV2 = MagicMock(return_value=client)
    return {"cohere": mod}, client


def test_cohere_reranker_uses_api_order():
    items = [
        MagicMock(index=2, relevance_score=0.8),
        MagicMock(index=0, relevance_score=0.6),
    ]
    modmap, client = _fake_cohere(items)
    with patch.dict(sys.modules, modmap):
        r = CohereReranker(api_key="key", model_name="m")
        out = r.rerank("q", _chunks("a", "b", "c"), top_k=2)

    assert [c["text"] for c in out] == ["c", "a"]  # index 2 → 0
    assert out[0]["rerank_score"] == 0.8
    client.rerank.assert_called_once()


def test_cohere_reranker_requires_api_key():
    modmap, _ = _fake_cohere([])
    with patch.dict(sys.modules, modmap):
        with pytest.raises(ValueError, match="COHERE_API_KEY"):
            CohereReranker(api_key="", model_name="m")


# ── RerankerFactory + graceful fallback ──────────────────────────────────────


def test_factory_none_returns_null():
    assert isinstance(RerankerFactory.create("none"), NullReranker)


def test_factory_invalid_type_falls_back_to_null():
    assert isinstance(RerankerFactory.create("khong-ton-tai"), NullReranker)


def test_factory_onnx_creates_onnx_when_available():
    with patch.dict(sys.modules, _fake_fastembed([0.5])):
        r = RerankerFactory.create("onnx")
    assert r.__class__.__name__ == "ONNXReranker"


def test_factory_onnx_fallback_when_import_fails():
    # Ép ImportError bằng cách chặn fastembed khỏi sys.modules
    with patch.dict(sys.modules, {"fastembed": None}):
        r = RerankerFactory.create("onnx")
    assert isinstance(r, NullReranker)


def test_factory_cohere_fallback_when_no_key():
    modmap, _ = _fake_cohere([])
    with (
        patch.dict(sys.modules, modmap),
        patch(
            "app.services.reranker.settings",
            dataclasses.replace(settings, cohere_api_key=""),
        ),
        patch.dict(sys.modules, {"fastembed": None}),
    ):
        # COHERE_API_KEY trống → CohereReranker raise; fastembed cũng "chưa cài"
        # → ONNXReranker raise → fallback Null (cascade cạn hết 2 tier).
        r = RerankerFactory.create("cohere")
    assert isinstance(r, NullReranker)


# ── apply_rerank / get_reranker ──────────────────────────────────────────────


def test_apply_rerank_runtime_error_falls_back():
    boom = MagicMock(spec=BaseReranker)
    boom.rerank.side_effect = RuntimeError("model chết")
    with patch("app.services.reranker.get_reranker", return_value=boom):
        out = apply_rerank("q", _chunks("a", "b", "c"), top_k=2)
    assert [c["text"] for c in out] == ["a", "b"]  # fallback giữ nguyên top_k


def test_get_reranker_is_singleton():
    import app.services.reranker as rr

    rr._reranker_singleton = None
    with patch.dict(sys.modules, {"fastembed": None}):  # onnx → fallback Null
        first = get_reranker()
        second = get_reranker()
    assert first is second
    rr._reranker_singleton = None  # dọn để không rò sang test khác
