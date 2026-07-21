from unittest.mock import AsyncMock, MagicMock

import fakeredis
import httpx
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
    """Fixture to mock memory service's Redis client with a FakeRedis instance."""
    fake_redis_client = fakeredis.FakeRedis(decode_responses=True)
    mocker.patch(
        "app.services.memory_service._get_redis_client", return_value=fake_redis_client
    )
    return fake_redis_client


def _mock_retrieval(mocker, chunks):
    mocker.patch(
        "app.services.rag_service.MultiQueryService.retrieve_and_merge",
        return_value=(chunks, ["query_1"], {}),
    )


def _mock_ollama_success(mocker, response_text="The policy is standard."):
    mock_response = MagicMock()
    mock_response.json.return_value = {
        "response": response_text,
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


def test_pydantic_validation_error_leakage(fake_redis):
    """Ensure invalid schema payloads fail early and do not write/modify Redis history."""
    session_id = "validation_error_session"

    # Case 1: Empty question (only spaces)
    payload = {"question": "   ", "session_id": session_id}
    resp = client.post("/rag/chat", json=payload)
    assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY
    assert len(fake_redis.keys(f"session:{session_id}*")) == 0

    # Case 2: Invalid session_id format
    payload = {"question": "Hello", "session_id": "invalid@session"}
    resp = client.post("/rag/chat", json=payload)
    assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY
    assert len(fake_redis.keys("session:*")) == 0


def test_empty_query_leakage(fake_redis):
    """Ensure omitted question payloads fail early and do not write/modify Redis history."""
    session_id = "empty_query_session"
    payload = {"session_id": session_id}
    resp = client.post("/rag/chat", json=payload)
    assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY
    assert len(fake_redis.keys(f"session:{session_id}*")) == 0


def test_ollama_timeout_leakage(mocker, fake_redis):
    """Ensure simulated Ollama timeouts/exceptions do not leak to Redis history."""
    session_id = "ollama_timeout_session"

    mock_chunk = SearchResultItem(
        chunk_id="chunk_id",
        doc_id="doc_id",
        source_file="doc.txt",
        score=0.9,
        excerpt="Company rules content...",
        metadata={},
    )
    _mock_retrieval(mocker, [mock_chunk])

    # RagService.ask sẽ raise RuntimeError khi httpx.post lỗi → chat.py fallback.
    mock_client = AsyncMock()
    mock_client.post = AsyncMock(side_effect=httpx.TimeoutException("Timeout"))
    mocker.patch(
        "app.services.rag_service.HttpClientManager.get_client",
        return_value=mock_client,
    )

    payload = {"question": "What is the policy?", "session_id": session_id}
    resp = client.post("/rag/chat", json=payload)

    assert resp.status_code == status.HTTP_200_OK
    data = resp.json()
    assert "Hệ thống AI đang xử lý" in data["answer"]

    # Verify no database records are saved for this session
    assert len(fake_redis.keys(f"session:{session_id}*")) == 0


def test_successful_chat_writes_to_redis(mocker, fake_redis):
    """Ensure a successful chat turn is written to Redis history with correct structure."""
    session_id = "success_session"

    mock_chunk = SearchResultItem(
        chunk_id="chunk_id",
        doc_id="doc_id",
        source_file="doc.txt",
        score=0.9,
        excerpt="Company rules content...",
        metadata={},
    )
    _mock_retrieval(mocker, [mock_chunk])
    _mock_ollama_success(mocker, "The policy is standard.")

    payload = {"question": "What is the policy?", "session_id": session_id}
    resp = client.post("/rag/chat", json=payload)

    assert resp.status_code == status.HTTP_200_OK
    assert resp.json()["answer"] == "The policy is standard."

    # Verify history is saved to Redis
    history_key = f"session:{session_id}:history"
    assert fake_redis.exists(history_key)

    history_len = fake_redis.llen(history_key)
    assert history_len == 2

    import json

    user_entry = json.loads(fake_redis.lindex(history_key, 0))
    ai_entry = json.loads(fake_redis.lindex(history_key, 1))

    assert user_entry == {"role": "user", "content": "What is the policy?"}
    assert ai_entry == {"role": "assistant", "content": "The policy is standard."}
