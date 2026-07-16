import fakeredis
import pytest
from fastapi import FastAPI, status
from fastapi.testclient import TestClient

from app.api.routes.chat import router
from app.schemas.search import SearchResultItem
from app.services.rag_service import RAGService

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


def test_build_prompt_history_formatting():
    """Verify that _build_prompt parses history using the correct 'role' and 'content' keys

    and builds the prompt correctly in chronological order.
    """
    rag_service = RAGService()
    question = "What is my favorite color?"
    chunks = [
        SearchResultItem(
            chunk_id="1",
            doc_id="doc1",
            source_file="colors.txt",
            score=0.9,
            excerpt="Some document excerpt",
            metadata={},
        )
    ]
    history = [
        {"role": "user", "content": "My favorite color is green."},
        {"role": "assistant", "content": "Got it! Your favorite color is green."},
        {"role": "user", "content": "Actually, I prefer blue."},
        {"role": "assistant", "content": "Okay, updated. You prefer blue."},
    ]

    prompt = rag_service._build_prompt(question, chunks, history)

    # Check for correct role/content format
    assert "User: My favorite color is green." in prompt
    assert "AI: Got it! Your favorite color is green." in prompt
    assert "User: Actually, I prefer blue." in prompt
    assert "AI: Okay, updated. You prefer blue." in prompt

    # Verify order: older messages should come first in chronological order
    idx1 = prompt.find("User: My favorite color is green.")
    idx2 = prompt.find("AI: Got it! Your favorite color is green.")
    idx3 = prompt.find("User: Actually, I prefer blue.")
    idx4 = prompt.find("AI: Okay, updated. You prefer blue.")
    idx5 = prompt.find(question)

    assert 0 <= idx1 < idx2 < idx3 < idx4 < idx5


def test_build_prompt_history_budget_limit():
    """Verify that history is pruned if it exceeds the history budget (800 chars)."""
    rag_service = RAGService()
    question = "Test?"
    chunks = []

    # 5 turns, each entry is ~250 chars (5 * 250 = 1250 chars, exceeding 800 budget)
    history = [
        {"role": "user", "content": "A" * 200},
        {"role": "assistant", "content": "B" * 200},
        {"role": "user", "content": "C" * 200},
        {"role": "assistant", "content": "D" * 200},
    ]

    prompt = rag_service._build_prompt(question, chunks, history)

    # Since we estimate newest first:
    # "AI: D...D" (len 204)
    # "User: C...C" (len 206)
    # total: 410 chars.
    # Next is "AI: B...B" (len 204). Total 614 chars.
    # Next is "User: A...A" (len 206). Total 820 chars (exceeds budget).
    # So "User: A...A" should NOT be in prompt, but B, C, D should be present.
    assert "D" * 200 in prompt
    assert "C" * 200 in prompt
    assert "B" * 200 in prompt
    assert "A" * 200 not in prompt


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

    # Mock MultiQueryService.retrieve_and_merge to return a high score chunk (pass guardrails)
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

    # Mock OllamaClient.call_with_retry to simulate exception
    mocker.patch(
        "app.services.rag_service.OllamaClient.call_with_retry",
        side_effect=RuntimeError("Ollama API timed out"),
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

    # Mock MultiQueryService.retrieve_and_merge to return a high score chunk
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

    # Mock OllamaClient.call_with_retry
    mocker.patch(
        "app.services.rag_service.OllamaClient.call_with_retry",
        return_value={
            "response": "The policy is standard.",
            "prompt_eval_count": 5,
            "eval_count": 8,
        },
    )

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
