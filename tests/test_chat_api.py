from unittest.mock import AsyncMock

import fakeredis
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes.chat import router

app = FastAPI()
app.include_router(router)
client = TestClient(app)


# RagService.ask (async) trả tuple 8 phần tử:
# (answer, sources, latency_ms, model, token_usage, confidence, top_score, sub_queries)
_ASK_OK = (
    "Test Answer",
    [],
    100.0,
    "llama3",
    {},
    "high",
    0.9,
    [],
)


@pytest.fixture(autouse=True)
def mock_dependencies(mocker):
    # Mock RagService (async ask)
    mock_rag = mocker.patch("app.api.routes.chat.RagService")
    mock_rag_instance = mock_rag.return_value
    mock_rag_instance.ask = AsyncMock(return_value=_ASK_OK)

    # Mock MemoryService to use FakeRedis
    fake_redis_client = fakeredis.FakeRedis(decode_responses=True)

    # We patch _get_redis_client in memory_service so it uses FakeRedis
    mocker.patch(
        "app.services.memory_service._get_redis_client", return_value=fake_redis_client
    )

    # Keep reference to fake_redis to assert keys
    return fake_redis_client


def test_dual_endpoints_same_behavior():
    payload = {"question": "Hello?", "session_id": "test_session"}

    resp_ask = client.post("/rag/ask", json=payload)
    resp_chat = client.post("/rag/chat", json=payload)

    assert resp_ask.status_code == 200
    assert resp_chat.status_code == 200

    # Ignore latency_ms which can differ slightly
    data_ask = resp_ask.json()
    data_chat = resp_chat.json()
    del data_ask["latency_ms"]
    del data_chat["latency_ms"]

    assert data_ask == data_chat


def test_session_none_does_not_save_to_redis(mock_dependencies):
    fake_redis_client = mock_dependencies

    # Call multiple times with session_id=None
    for _ in range(3):
        resp = client.post("/rag/chat", json={"question": "Hello?"})
        assert resp.status_code == 200
        assert resp.json()["session_id"] is None

    # Actively verify that NO keys starting with 'session:None' were created
    keys = fake_redis_client.keys("session:None*")
    assert len(keys) == 0


def test_is_error_does_not_save_to_redis(mocker, mock_dependencies):
    fake_redis_client = mock_dependencies

    # Overwrite the mock: RagService.ask raise RuntimeError → chat.py fallback + không lưu.
    mock_rag = mocker.patch("app.api.routes.chat.RagService")
    mock_rag_instance = mock_rag.return_value
    mock_rag_instance.ask = AsyncMock(side_effect=RuntimeError("Ollama down"))

    session_id = "error_test_session"
    resp = client.post(
        "/rag/chat", json={"question": "Hello?", "session_id": session_id}
    )
    assert resp.status_code == 200
    assert resp.json()["answer"].startswith("Hệ thống AI đang xử lý")

    # Verify it didn't save to Redis
    keys = fake_redis_client.keys(f"session:{session_id}*")
    assert len(keys) == 0
