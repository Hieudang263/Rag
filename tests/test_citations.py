"""
Test Citations — Task 3.2.1 & 3.2.2
===================================
Verify sources[] trong response RAG:
  - 3.2.1: mỗi phần tử đủ 5 trường {source_file, doc_id, chunk_id, score, excerpt};
           excerpt là text GỐC của chunk (≤ 200 ký tự), không do LLM sinh.
  - 3.2.2: sources sắp xếp giảm dần theo score; confidence thấp → sources = [].
"""

from unittest.mock import AsyncMock, MagicMock

import fakeredis
import pytest
from fastapi import FastAPI, status
from fastapi.testclient import TestClient

from app.api.routes.chat import router
from app.schemas.search import SearchResultItem

app = FastAPI()
app.include_router(router)
client = TestClient(app)


@pytest.fixture
def fake_redis(mocker):
    """Mock Redis của memory service bằng FakeRedis (không cần Redis thật)."""
    fake_redis_client = fakeredis.FakeRedis(decode_responses=True)
    mocker.patch(
        "app.services.memory_service._get_redis_client", return_value=fake_redis_client
    )
    return fake_redis_client


def _mock_llm(mocker):
    """Mock LLM generate — câu trả lời cố định, KHÁC với excerpt của chunk."""
    mock_response = MagicMock()
    mock_response.json.return_value = {
        "response": "Đây là câu trả lời do LLM sinh ra.",
        "prompt_eval_count": 5,
        "eval_count": 8,
    }
    mock_response.raise_for_status = MagicMock()
    mock_client = AsyncMock()
    mock_client.post = AsyncMock(return_value=mock_response)
    mocker.patch(
        "app.services.rag_service.HttpClientManager.get_client",
        return_value=mock_client,
    )


def _mock_retrieval(mocker, chunks):
    """Mock khâu retrieve — trả về đúng danh sách chunk truyền vào và mock reranker."""
    mocker.patch(
        "app.services.rag_service.MultiQueryService.retrieve_and_merge",
        return_value=(chunks, ["query_1"], {}),
    )
    mocker.patch(
        "app.services.rag_service.apply_rerank",
        side_effect=lambda q, c, k: c[:k],
    )


def test_sources_have_all_five_fields(fake_redis, mocker):
    """3.2.1: mỗi phần tử sources phải có đúng 5 trường."""
    chunk = SearchResultItem(
        chunk_id="chunk-1",
        doc_id="doc-1",
        source_file="policy.txt",
        score=0.9,
        excerpt="Nội dung quy định gốc của công ty.",
        metadata={},
    )
    _mock_retrieval(mocker, [chunk])
    _mock_llm(mocker)

    resp = client.post("/rag/chat", json={"question": "Quy định là gì?"})

    assert resp.status_code == status.HTTP_200_OK
    sources = resp.json()["sources"]
    assert len(sources) == 1
    assert set(sources[0].keys()) == {
        "source_file",
        "doc_id",
        "chunk_id",
        "score",
        "excerpt",
    }
    assert sources[0]["source_file"] == "policy.txt"
    assert sources[0]["doc_id"] == "doc-1"
    assert sources[0]["chunk_id"] == "chunk-1"
    assert sources[0]["score"] == pytest.approx(0.9)


def test_excerpt_is_original_chunk_text_not_llm(fake_redis, mocker):
    """3.2.1: excerpt lấy từ text GỐC của chunk (≤200), KHÔNG phải câu LLM sinh."""
    original_text = "Đoạn văn bản gốc trích từ tài liệu nguồn, dùng làm citation."
    chunk = SearchResultItem(
        chunk_id="chunk-1",
        doc_id="doc-1",
        source_file="policy.txt",
        score=0.9,
        excerpt=original_text,
        metadata={},
    )
    _mock_retrieval(mocker, [chunk])
    _mock_llm(mocker)

    resp = client.post("/rag/chat", json={"question": "Nội dung tài liệu?"})

    assert resp.status_code == status.HTTP_200_OK
    body = resp.json()
    excerpt = body["sources"][0]["excerpt"]
    # Đúng bằng text gốc, khác hẳn answer do LLM sinh, và ≤ 200 ký tự.
    assert excerpt == original_text
    assert excerpt != body["answer"]
    assert len(excerpt) <= 200


def test_sources_sorted_by_score_desc(fake_redis, mocker):
    """3.2.2: sources phải được sắp xếp giảm dần theo score (thứ tự đầu vào lộn xộn)."""
    chunks = [
        SearchResultItem(
            chunk_id="c-low",
            doc_id="d-low",
            source_file="a.txt",
            score=0.70,
            excerpt="chunk score thấp",
            metadata={},
        ),
        SearchResultItem(
            chunk_id="c-high",
            doc_id="d-high",
            source_file="b.txt",
            score=0.95,
            excerpt="chunk score cao nhất",
            metadata={},
        ),
        SearchResultItem(
            chunk_id="c-mid",
            doc_id="d-mid",
            source_file="c.txt",
            score=0.82,
            excerpt="chunk score giữa",
            metadata={},
        ),
    ]
    _mock_retrieval(mocker, chunks)
    _mock_llm(mocker)

    resp = client.post("/rag/chat", json={"question": "Câu hỏi bất kỳ?"})

    assert resp.status_code == status.HTTP_200_OK
    scores = [s["score"] for s in resp.json()["sources"]]
    assert scores == sorted(scores, reverse=True)
    assert scores == [pytest.approx(0.95), pytest.approx(0.82), pytest.approx(0.70)]


def test_low_confidence_returns_empty_sources(fake_redis, mocker):
    """3.2.2: confidence thấp (max score < ngưỡng guardrail) → sources = []."""
    chunk = SearchResultItem(
        chunk_id="chunk-1",
        doc_id="doc-1",
        source_file="policy.txt",
        score=0.1,  # < settings.rag_min_score (mặc định 0.5)
        excerpt="nội dung không liên quan",
        metadata={},
    )
    _mock_retrieval(mocker, [chunk])
    # LLM không được gọi ở nhánh guardrail — nếu mock cũng không sao.

    resp = client.post("/rag/chat", json={"question": "Câu hỏi ngoài phạm vi?"})

    assert resp.status_code == status.HTTP_200_OK
    body = resp.json()
    assert body["sources"] == []
    assert "không tìm thấy" in body["answer"].lower()
