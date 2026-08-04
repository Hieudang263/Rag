"""
Unit test cho Semantic Response Cache.

Trọng tâm là phần DỄ SAI NHẤT: vô hiệu hoá cache. Một cache trả về câu trả lời
cũ sau khi tài liệu đã đổi thì tệ hơn là không có cache.
"""

from __future__ import annotations

import time
from unittest.mock import MagicMock, patch

import pytest

from app.services.semantic_cache_service import (
    SemanticCacheService,
    cache_collection_name,
)


@pytest.fixture
def cache():
    """Service đã bật cache, client Qdrant được thay bằng mock."""
    svc = SemanticCacheService()
    svc.enabled = True
    svc.threshold = 0.95
    svc.ttl_seconds = 3600
    svc._client = MagicMock()
    svc._ensured = True  # bỏ qua ensure_dense_collection
    return svc


def _hit(score: float, **payload):
    base = {
        "question": "Công ty làm về lĩnh vực gì?",
        "answer": "Công ty làm về phần mềm.",
        "sources": [{"source_file": "a.pdf"}],
        "confidence": "high",
        "top_score": 0.9,
        "include_footer": True,
        "created_at": time.time(),
        "corpus_version": 1,
    }
    base.update(payload)
    return {"id": "p1", "score": score, "payload": base}


def test_lookup_returns_payload_when_similarity_above_threshold(cache):
    cache._client.search_dense.return_value = [_hit(0.97)]

    result = cache.lookup([0.1, 0.2], include_footer=True)

    assert result is not None
    assert result["answer"] == "Công ty làm về phần mềm."
    assert result["cache_score"] == 0.97


def test_lookup_returns_none_when_similarity_below_threshold(cache):
    """Dưới ngưỡng → miss. Thà bỏ lỡ cache còn hơn trả lời sai câu hỏi khác."""
    cache._client.search_dense.return_value = [_hit(0.80)]

    assert cache.lookup([0.1, 0.2], include_footer=True) is None


def test_lookup_filters_by_corpus_version_and_ttl(cache):
    """Filter gửi lên Qdrant phải chặn cả entry sai corpus_version lẫn quá TTL."""
    cache._client.search_dense.return_value = []

    with patch(
        "app.services.semantic_cache_service.get_corpus_version", return_value=7
    ):
        cache.lookup([0.1], include_footer=True)

    sent_filter = cache._client.search_dense.call_args.kwargs["query_filter"]
    conditions = {c["key"]: c for c in sent_filter["must"]}

    assert conditions["corpus_version"]["match"]["value"] == 7
    assert conditions["include_footer"]["match"]["value"] is True
    # TTL: chỉ nhận entry tạo trong khoảng ttl_seconds gần đây
    assert conditions["created_at"]["range"]["gte"] == pytest.approx(
        time.time() - cache.ttl_seconds, abs=5
    )


def test_lookup_separates_include_footer_variants(cache):
    """Bản có footer và không footer là 2 chuỗi answer khác nhau → phải tách."""
    cache._client.search_dense.return_value = []

    cache.lookup([0.1], include_footer=False)

    sent_filter = cache._client.search_dense.call_args.kwargs["query_filter"]
    conditions = {c["key"]: c for c in sent_filter["must"]}
    assert conditions["include_footer"]["match"]["value"] is False


def test_store_records_current_corpus_version(cache):
    with patch(
        "app.services.semantic_cache_service.get_corpus_version", return_value=42
    ):
        cache.store(
            question="q",
            embedding=[0.1],
            answer="a",
            sources=[],
            confidence="high",
            top_score=0.9,
            include_footer=True,
        )

    point = cache._client.upsert.call_args[0][0][0]
    assert point.payload["corpus_version"] == 42
    assert point.payload["answer"] == "a"
    assert point.payload["include_footer"] is True


def test_disabled_cache_does_nothing(cache):
    cache.enabled = False

    assert cache.lookup([0.1]) is None
    cache.store("q", [0.1], "a", [], "high", 0.9)

    cache._client.search_dense.assert_not_called()
    cache._client.upsert.assert_not_called()


def test_lookup_swallows_backend_errors_as_miss(cache):
    """Qdrant lỗi → coi như cache miss, KHÔNG được làm hỏng luồng trả lời."""
    cache._client.search_dense.side_effect = RuntimeError("Qdrant sập")

    assert cache.lookup([0.1]) is None


def test_store_swallows_backend_errors(cache):
    cache._client.upsert.side_effect = RuntimeError("Qdrant sập")

    cache.store("q", [0.1], "a", [], "high", 0.9)  # không được raise


def test_cache_uses_separate_collection():
    """Cache phải nằm ở collection riêng, không trộn vào collection tài liệu."""
    from app.core.config import settings

    assert cache_collection_name() != settings.collection_name
    assert cache_collection_name().startswith(settings.collection_name)


# ---------------------------------------------------------------------------
# corpus_version — cơ chế vô hiệu hoá cache khi tài liệu thay đổi
# ---------------------------------------------------------------------------


def test_upsert_on_primary_collection_bumps_corpus_version():
    """Ingest tài liệu → corpus_version tăng → cache cũ mất hiệu lực."""
    from app.clients.qdrant_client import QdrantClient, QdrantPoint
    from app.core.config import settings

    client = QdrantClient()  # collection tài liệu chính
    with (
        patch.object(client, "_request"),
        patch("app.clients.qdrant_client.bump_corpus_version") as mock_bump,
    ):
        client.upsert([QdrantPoint(id="p1", vector=[0.1], payload={})])

    assert client.collection == settings.collection_name
    mock_bump.assert_called_once()


def test_delete_on_primary_collection_bumps_corpus_version():
    """Xoá tài liệu cũng phải vô hiệu hoá cache."""
    from app.clients.qdrant_client import QdrantClient

    client = QdrantClient()
    with (
        patch.object(client, "_request"),
        patch("app.clients.qdrant_client.bump_corpus_version") as mock_bump,
    ):
        client._delete_by_filter({"must": []})

    mock_bump.assert_called_once()


def test_writing_to_cache_collection_does_not_bump_corpus_version():
    """Điểm dễ sai chí mạng: nếu ghi cache cũng bump version thì mỗi lần lưu một
    câu trả lời sẽ tự làm mất hiệu lực toàn bộ cache → cache không bao giờ hit."""
    from app.clients.qdrant_client import QdrantClient, QdrantPoint

    client = QdrantClient(collection=cache_collection_name())
    with (
        patch.object(client, "_request"),
        patch("app.clients.qdrant_client.bump_corpus_version") as mock_bump,
    ):
        client.upsert([QdrantPoint(id="p1", vector=[0.1], payload={})])

    mock_bump.assert_not_called()


# ---------------------------------------------------------------------------
# Tích hợp vào RagService.ask()
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ask_cache_hit_skips_retrieval_and_llm():
    """Cache hit phải bỏ qua TOÀN BỘ phần đắt: retrieval + rerank + sinh text.
    Đây là lý do tồn tại của cache — giảm tải, không chỉ giảm độ trễ."""
    from unittest.mock import AsyncMock

    from app.services.rag_service import RagService

    with patch("app.services.rag_service.settings") as mock_settings:
        mock_settings.semantic_cache_enabled = True
        mock_settings.reranker_type = "none"
        mock_settings.rag_min_score = 0.5
        mock_settings.rag_min_rerank_score = 0.5
        mock_settings.top_k = 5
        service = RagService()
        service._search_chunks = AsyncMock()

        cached_payload = {
            "answer": "Câu trả lời đã lưu.",
            "sources": [{"source_file": "a.pdf"}],
            "confidence": "high",
            "top_score": 0.91,
        }
        with (
            patch.object(RagService, "_embed_question", AsyncMock(return_value=[0.1])),
            patch("app.services.rag_service.SemanticCacheService") as mock_cache_cls,
            patch("app.services.rag_service.HttpClientManager") as mock_http,
        ):
            mock_cache_cls.return_value.lookup.return_value = cached_payload

            answer, sources, _lat, _model, token_usage, confidence, top_score, subs = (
                await service.ask("Câu hỏi", include_footer=False)
            )

    assert answer == "Câu trả lời đã lưu."
    assert sources == [{"source_file": "a.pdf"}]
    assert confidence == "high"
    assert top_score == 0.91
    assert subs == []
    # Không tốn token sinh text, không gọi retrieval, không gọi Ollama generate.
    assert token_usage == {
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
    }
    service._search_chunks.assert_not_called()
    mock_http.get_client.assert_not_called()


@pytest.mark.asyncio
async def test_ask_with_history_bypasses_cache_entirely():
    """Có history → cùng câu chữ mang nghĩa khác nhau, không được dùng chung
    cache. Kiểm tra là KHÔNG hề tra cứu, chứ không chỉ là không hit."""
    from unittest.mock import AsyncMock

    from app.services.rag_service import RagService

    with patch("app.services.rag_service.settings") as mock_settings:
        mock_settings.semantic_cache_enabled = True
        mock_settings.reranker_type = "none"
        mock_settings.rag_min_score = 0.5
        mock_settings.rag_min_rerank_score = 0.9  # ép guardrail chặn, dừng sớm
        mock_settings.top_k = 5
        service = RagService()
        service._search_chunks = AsyncMock(
            return_value=(
                [{"chunk_id": "1", "source_file": "a", "text": "t", "score": 0.1}],
                [],
                {},
            )
        )

        with patch("app.services.rag_service.SemanticCacheService") as mock_cache_cls:
            await service.ask(
                "Câu hỏi", history=[{"role": "user", "content": "trước đó"}]
            )

    mock_cache_cls.assert_not_called()
