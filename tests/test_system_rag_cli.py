"""Chuyển đổi từ scripts/test_rag.sh và scripts/test_rag_empty_index.sh sang

pytest module.
"""

from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


@patch("app.api.routes.chat.RagService")
@patch("app.api.routes.chat.MemoryService")
def test_rag_ask_endpoint(mock_memory_cls, mock_rag_cls, client):
    mock_rag = mock_rag_cls.return_value
    mock_rag.ask = AsyncMock(
        return_value=(
            "Tài liệu nói về...",
            [],
            12.5,
            "llama3.2",
            {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            "high",
            0.85,
            [],
        )
    )

    response = client.post(
        "/rag/ask", json={"question": "What is this document about?"}
    )
    assert response.status_code == 200
    assert response.json()["answer"] == "Tài liệu nói về..."


@patch("app.api.routes.chat.RagService")
@patch("app.api.routes.chat.MemoryService")
def test_rag_chat_endpoint(mock_memory_cls, mock_rag_cls, client):
    mock_rag = mock_rag_cls.return_value
    mock_rag.ask = AsyncMock(
        return_value=(
            "Quy định đi trễ là...",
            [],
            15.0,
            "llama3.2",
            {"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30},
            "high",
            0.85,
            [],
        )
    )

    response = client.post(
        "/rag/chat",
        json={
            "session_id": "test-session-123",
            "question": "Quy định đi trễ như thế nào?",
        },
    )
    assert response.status_code == 200
    assert response.json()["session_id"] == "test-session-123"


@patch("app.api.routes.chat.RagService")
@patch("app.api.routes.chat.MemoryService")
def test_rag_empty_index(mock_memory_cls, mock_rag_cls, client):
    mock_rag = mock_rag_cls.return_value
    mock_rag.ask = AsyncMock(
        return_value=(
            "Hệ thống chưa có tài liệu nào được lập chỉ mục.",
            [],
            2.0,
            "llama3.2",
            {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
            "low",
            0.0,
            [],
        )
    )

    response = client.post("/rag/ask", json={"question": "Câu hỏi với DB trống"})
    assert response.status_code == 200
    assert "chưa có tài liệu" in response.json()["answer"].lower()
