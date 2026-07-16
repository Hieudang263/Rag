import fakeredis
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes.chat import router

app = FastAPI()
app.include_router(router)
client = TestClient(app)


@pytest.fixture(autouse=True)
def mock_dependencies(mocker):
    # Mock RAGService
    mock_rag = mocker.patch("app.api.routes.chat.RAGService")
    mock_rag_instance = mock_rag.return_value
    mock_rag_instance.ask.return_value = {
        "answer": "Test Answer",
        "sources": [],
        "sub_queries": [],
        "latency_ms": 100.0,
        "token_usage": {},
        "is_error": False,
    }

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

    # Overwrite the mock to return is_error = True
    mock_rag = mocker.patch("app.api.routes.chat.RAGService")
    mock_rag_instance = mock_rag.return_value
    mock_rag_instance.ask.return_value = {
        "answer": "Hệ thống AI đang xử lý quá nhiều yêu cầu, vui lòng thử lại sau ít phút.",
        "sources": [],
        "sub_queries": [],
        "latency_ms": 100.0,
        "token_usage": {},
        "is_error": True,
    }

    session_id = "error_test_session"
    resp = client.post(
        "/rag/chat", json={"question": "Hello?", "session_id": session_id}
    )
    assert resp.status_code == 200
    assert resp.json()["answer"].startswith("Hệ thống AI đang xử lý")

    # Verify it didn't save to Redis
    keys = fake_redis_client.keys(f"session:{session_id}*")
    assert len(keys) == 0
