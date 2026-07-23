import json
from unittest.mock import AsyncMock, MagicMock

import fakeredis
import pytest
import redis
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


@pytest.fixture
def mock_rag_dependencies(mocker):
    """Mock RAG dependencies (retrieval and LLM generation) to ensure clean pipeline runs."""
    mock_chunk = SearchResultItem(
        chunk_id="chunk_id",
        doc_id="doc_id",
        source_file="doc.txt",
        score=0.9,
        excerpt="Company rules content...",
        metadata={},
    )
    mocker.patch(
        "app.services.rag_service.MultiQueryService.retrieve_and_merge",
        return_value=([mock_chunk], ["query_1"], {}),
    )
    mock_response = MagicMock()
    mock_response.json.return_value = {
        "response": "The policy is standard.",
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


def test_unicode_sequences_in_question(fake_redis, mock_rag_dependencies):
    """Verify Unicode sequences (emojis, accents, non-BMP characters, control chars) in the question

    do not cause leakage or serialization crashes.
    """
    session_id = "unicode_question_session"
    unicode_question = "Câu hỏi tiếng Việt có dấu và emoji 🌟🚀 \u4e2d\u6587 \u0000"

    payload = {"question": unicode_question, "session_id": session_id}
    resp = client.post("/rag/chat", json=payload)

    assert resp.status_code == status.HTTP_200_OK
    assert resp.json()["answer"] == "The policy is standard."

    # Check that it is successfully stored in Redis with the exact Unicode sequence (ignoring stripped null bytes if any, or including it depending on parser)
    history_key = f"session:{session_id}:history"
    assert fake_redis.exists(history_key)

    user_entry = json.loads(fake_redis.lindex(history_key, 0))
    # Note: \u0000 might be preserved in json.dumps or stripped, check that the rest matches
    assert "Câu hỏi tiếng Việt" in user_entry["content"]
    assert "🌟🚀" in user_entry["content"]


def test_unicode_sequences_in_session_id(fake_redis):
    """Verify session IDs containing Unicode sequences (e.g. session-✨) are rejected by schema validation

    and do not leak anything to Redis.
    """
    # Unicode session ID
    session_id = "session-✨"
    payload = {"question": "What is the policy?", "session_id": session_id}
    resp = client.post("/rag/chat", json=payload)

    assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY
    # Verify no keys created in Redis
    assert len(fake_redis.keys("session:*")) == 0


def test_binary_payloads_in_json(fake_redis):
    """Verify raw binary data in session ID or invalid JSON payload is blocked and does not write to Redis."""
    # Attempt to send raw non-UTF-8 bytes or bad JSON format.
    # Note: TestClient post with content containing invalid JSON formatting.
    resp = client.post(
        "/rag/chat",
        content=b'{"question": "Hello", "session_id": "session\xff"}',
        headers={"Content-Type": "application/json"},
    )
    # The JSON parser or validation will fail
    assert resp.status_code in (
        status.HTTP_400_BAD_REQUEST,
        status.HTTP_422_UNPROCESSABLE_ENTITY,
    )
    assert len(fake_redis.keys("session:*")) == 0


def test_very_large_session_ids(fake_redis):
    """Verify session IDs exceeding 128 characters are rejected and do not write to Redis."""
    large_session_id = "a" * 129
    payload = {"question": "Hello", "session_id": large_session_id}
    resp = client.post("/rag/chat", json=payload)

    assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY
    assert len(fake_redis.keys("session:*")) == 0


def test_session_id_at_limit(fake_redis, mock_rag_dependencies):
    """Verify session IDs of exactly 128 characters are accepted and write to Redis correctly."""
    limit_session_id = "a" * 128
    payload = {"question": "Hello", "session_id": limit_session_id}
    resp = client.post("/rag/chat", json=payload)

    assert resp.status_code == status.HTTP_200_OK
    assert fake_redis.exists(f"session:{limit_session_id}:history")


def test_simultaneous_connection_drops_during_pipeline(
    mocker, fake_redis, mock_rag_dependencies
):
    """Verify that a connection drop (exception) during Redis pipeline execution does not cause leakage

    or leave corrupted partial states, and is handled gracefully.
    """
    session_id = "conn_drop_session"

    # Mock the pipeline execute function to raise a connection error
    original_pipeline = fake_redis.pipeline

    def mock_pipeline(*args, **kwargs):
        pipe = original_pipeline(*args, **kwargs)
        # Mock execute to raise ConnectionError
        pipe.execute = MagicMock(
            side_effect=redis.exceptions.ConnectionError(
                "Connection lost during pipeline execute"
            )
        )
        return pipe

    mocker.patch.object(fake_redis, "pipeline", side_effect=mock_pipeline)

    payload = {"question": "Is this secure?", "session_id": session_id}

    # Connection error from Redis should bubble up as a 500 error or be handled.
    # In our code, it's not caught, so it propagates.
    with pytest.raises(redis.exceptions.ConnectionError):
        client.post("/rag/chat", json=payload)

    # Since the execute failed, no data must have been written/committed to Redis for this session
    assert not fake_redis.exists(f"session:{session_id}:history")
    assert len(fake_redis.keys(f"session:{session_id}*")) == 0


def test_rag_ask_no_session_id_no_leakage(fake_redis, mock_rag_dependencies):
    """Verify that sending a request to /rag/ask (or /rag/chat with session_id=None)

    does not write anything to Redis.
    """
    payload = {"question": "Hello world", "session_id": None}
    resp = client.post("/rag/ask", json=payload)

    assert resp.status_code == status.HTTP_200_OK
    assert len(fake_redis.keys("session:*")) == 0


def test_empty_or_whitespace_only_question(fake_redis):
    """Verify that whitespace-only questions are caught by FastAPI custom validators

    and no Redis entries are created.
    """
    session_id = "empty_question_session"
    payload = {"question": "   \n  \t ", "session_id": session_id}
    resp = client.post("/rag/chat", json=payload)

    assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY
    assert len(fake_redis.keys("session:*")) == 0
