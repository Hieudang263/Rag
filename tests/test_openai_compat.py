"""
Unit test cho endpoint OpenAI-compatible (/v1/models, /v1/chat/completions)
dùng cho Open WebUI — mock RagService, KHÔNG gọi Ollama/Qdrant thật.
"""

from __future__ import annotations

import dataclasses
import json
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes.openai_compat import (
    FLASH_MODEL_ID,
    FLASH_TOP_K,
    PRO_MODEL_ID,
    PRO_TEMPERATURE,
    PRO_TOP_K,
    router,
)
from app.core.config import settings

app = FastAPI()
app.include_router(router)
client = TestClient(app)

API_KEY = "test-secret-key"
AUTH_HEADER = {"Authorization": f"Bearer {API_KEY}"}

# RagService.ask (async) trả tuple 8 phần tử.
_ASK_OK = (
    "Câu trả lời mẫu.",
    [],
    100.0,
    "llama3.2",
    {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
    "high",
    0.9,
    [],
)

_ASK_EMPTY_INDEX = (
    "Chưa có tài liệu, vui lòng POST /ingest/run trước",
    [],
    1.0,
    "llama3.2",
    {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
    "no_data",
    0.0,
    [],
)


def _sse_lines(content_chunks: list[str]) -> list[str]:
    """Dựng chuỗi SSE tự chế giống RagService.ask_stream (data: {...}\\n\\n)."""
    out = [
        f"data: {json.dumps({'content': c, 'is_final': False}, ensure_ascii=False)}\n\n"
        for c in content_chunks[:-1]
    ]
    out.append(
        f"data: {json.dumps({'content': content_chunks[-1], 'is_final': True, 'sources': [], 'sub_queries': [], 'token_usage': {}, 'latency_ms': 1.0}, ensure_ascii=False)}\n\n"
    )
    return out


@pytest.fixture(autouse=True)
def _settings_with_key(mocker):
    mocker.patch(
        "app.api.routes.openai_compat.settings",
        dataclasses.replace(settings, openai_compat_api_key=API_KEY),
    )


@pytest.fixture
def mock_rag(mocker):
    mock_cls = mocker.patch("app.api.routes.openai_compat.RagService")
    instance = mock_cls.return_value
    instance.ask = AsyncMock(return_value=_ASK_OK)
    instance.ask_stream = MagicMock(return_value=iter(_sse_lines(["Xin ", "chào"])))
    return instance


# ── Auth ─────────────────────────────────────────────────────────────────────


def test_missing_auth_header_returns_401():
    resp = client.get("/v1/models")
    assert resp.status_code == 401


def test_wrong_api_key_returns_401(mock_rag):
    resp = client.post(
        "/v1/chat/completions",
        json={"messages": [{"role": "user", "content": "hi"}]},
        headers={"Authorization": "Bearer sai-token"},
    )
    assert resp.status_code == 401


def test_empty_configured_key_rejects_everything(mocker):
    mocker.patch(
        "app.api.routes.openai_compat.settings",
        dataclasses.replace(settings, openai_compat_api_key=""),
    )
    resp = client.get("/v1/models", headers=AUTH_HEADER)
    assert resp.status_code == 401


# ── /v1/models ───────────────────────────────────────────────────────────────


def test_list_models_returns_pro_and_flash():
    resp = client.get("/v1/models", headers=AUTH_HEADER)
    assert resp.status_code == 200
    data = resp.json()
    assert data["object"] == "list"
    ids = {m["id"] for m in data["data"]}
    assert ids == {PRO_MODEL_ID, FLASH_MODEL_ID}


# ── /v1/chat/completions — non-stream ───────────────────────────────────────


def test_chat_completions_non_stream_schema(mock_rag):
    resp = client.post(
        "/v1/chat/completions",
        json={"messages": [{"role": "user", "content": "Xin chào"}], "stream": False},
        headers=AUTH_HEADER,
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["object"] == "chat.completion"
    assert data["choices"][0]["message"]["content"] == "Câu trả lời mẫu."
    assert data["choices"][0]["finish_reason"] == "stop"
    assert data["usage"]["total_tokens"] == 15

    mock_rag.ask.assert_awaited_once()
    assert mock_rag.ask.call_args.kwargs["question"] == "Xin chào"


# ── Pro / Flash (RAG Fusion toggle) ─────────────────────────────────────────


def test_pro_model_enables_multi_query(mock_rag):
    resp = client.post(
        "/v1/chat/completions",
        json={
            "model": PRO_MODEL_ID,
            "messages": [{"role": "user", "content": "Xin chào"}],
            "stream": False,
        },
        headers=AUTH_HEADER,
    )
    assert resp.status_code == 200
    assert mock_rag.ask.call_args.kwargs["use_multi_query"] is True
    assert mock_rag.ask.call_args.kwargs["temperature"] == PRO_TEMPERATURE
    assert mock_rag.ask.call_args.kwargs["top_k"] == PRO_TOP_K


def test_flash_model_disables_multi_query(mock_rag):
    resp = client.post(
        "/v1/chat/completions",
        json={
            "model": FLASH_MODEL_ID,
            "messages": [{"role": "user", "content": "Xin chào"}],
            "stream": False,
        },
        headers=AUTH_HEADER,
    )
    assert resp.status_code == 200
    assert mock_rag.ask.call_args.kwargs["use_multi_query"] is False
    assert mock_rag.ask.call_args.kwargs["temperature"] is None
    assert mock_rag.ask.call_args.kwargs["top_k"] == FLASH_TOP_K


def test_default_model_behaves_like_pro(mock_rag):
    resp = client.post(
        "/v1/chat/completions",
        json={"messages": [{"role": "user", "content": "Xin chào"}], "stream": False},
        headers=AUTH_HEADER,
    )
    assert resp.status_code == 200
    assert mock_rag.ask.call_args.kwargs["use_multi_query"] is True
    assert mock_rag.ask.call_args.kwargs["temperature"] == PRO_TEMPERATURE


def test_history_is_capped_to_chat_window_size(mock_rag):
    """Open WebUI gửi lại TOÀN BỘ hội thoại — history phải bị cắt còn tối đa
    chat_window_size * 2 message, KHÔNG được truyền nguyên vẹn (bug đã tìm
    thấy: history dài nuốt hết ngân sách token của truncate_context())."""
    many_messages = [
        {"role": "user" if i % 2 == 0 else "assistant", "content": f"msg-{i}"}
        for i in range(50)
    ]
    many_messages.append({"role": "user", "content": "Câu hỏi cuối"})

    resp = client.post(
        "/v1/chat/completions",
        json={"messages": many_messages, "stream": False},
        headers=AUTH_HEADER,
    )
    assert resp.status_code == 200
    history = mock_rag.ask.call_args.kwargs["history"]
    assert len(history) == settings.chat_window_size * 2
    assert mock_rag.ask.call_args.kwargs["question"] == "Câu hỏi cuối"


# ── /v1/chat/completions — stream ───────────────────────────────────────────


def test_chat_completions_stream_ends_with_done(mock_rag):
    resp = client.post(
        "/v1/chat/completions",
        json={"messages": [{"role": "user", "content": "Xin chào"}], "stream": True},
        headers=AUTH_HEADER,
    )
    assert resp.status_code == 200
    body = resp.text
    lines = [ln for ln in body.split("\n\n") if ln.strip()]
    assert lines[-1] == "data: [DONE]"

    contents = []
    for line in lines[:-1]:
        payload = json.loads(line[len("data: ") :])
        assert payload["object"] == "chat.completion.chunk"
        if payload["choices"]:
            contents.append(payload["choices"][0]["delta"].get("content", ""))
    assert "".join(contents) == _ASK_OK[0]


def test_stream_interrupted_still_ends_with_done(mock_rag):
    """RagService.ask raise giữa chừng -> vẫn phải nhận được [DONE], không để
    Open WebUI treo spinner vô hạn (fallback message thay vì lỗi 500)."""

    mock_rag.ask = AsyncMock(side_effect=RuntimeError("Ollama sập"))

    resp = client.post(
        "/v1/chat/completions",
        json={"messages": [{"role": "user", "content": "hỏi"}], "stream": True},
        headers=AUTH_HEADER,
    )
    assert resp.status_code == 200
    lines = [ln for ln in resp.text.split("\n\n") if ln.strip()]
    assert lines[-1] == "data: [DONE]"


# ── Edge cases ───────────────────────────────────────────────────────────────


def test_messages_without_user_role_returns_400(mock_rag):
    resp = client.post(
        "/v1/chat/completions",
        json={"messages": [{"role": "system", "content": "You are helpful"}]},
        headers=AUTH_HEADER,
    )
    assert resp.status_code == 400


def test_system_role_is_filtered_from_history(mock_rag):
    """Sửa 1: Đảm bảo message role='system' bị lọc bỏ khỏi history."""
    resp = client.post(
        "/v1/chat/completions",
        json={
            "messages": [
                {"role": "user", "content": "hello"},
                {"role": "assistant", "content": "hi there"},
                {"role": "system", "content": "### Task: huge context from open webui"},
                {"role": "user", "content": "what is this?"},
            ],
            "stream": False,
        },
        headers=AUTH_HEADER,
    )
    assert resp.status_code == 200

    # Kiểm tra history truyền vào `ask`
    history = mock_rag.ask.call_args.kwargs["history"]
    # Nên chỉ còn 2 message đầu (user "hello" và assistant "hi there")
    assert len(history) == 2
    assert history[0]["role"] == "user"
    assert history[0]["content"] == "hello"
    assert history[1]["role"] == "assistant"
    assert history[1]["content"] == "hi there"

    # Message system phải biến mất
    assert all(m["role"] != "system" for m in history)

    # Câu hỏi phải là tin nhắn cuối cùng (đã lọc)
    assert mock_rag.ask.call_args.kwargs["question"] == "what is this?"


def test_multimodal_content_list_extracts_text_only(mock_rag):
    content = [
        {"type": "text", "text": "Giải thích ảnh này"},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,xxx"}},
    ]
    resp = client.post(
        "/v1/chat/completions",
        json={"messages": [{"role": "user", "content": content}], "stream": False},
        headers=AUTH_HEADER,
    )
    assert resp.status_code == 200
    assert mock_rag.ask.call_args.kwargs["question"] == "Giải thích ảnh này"


def test_empty_qdrant_index_returns_200_not_error(mocker):
    mock_cls = mocker.patch("app.api.routes.openai_compat.RagService")
    instance = mock_cls.return_value
    instance.ask = AsyncMock(return_value=_ASK_EMPTY_INDEX)

    resp = client.post(
        "/v1/chat/completions",
        json={"messages": [{"role": "user", "content": "hỏi gì đó"}], "stream": False},
        headers=AUTH_HEADER,
    )
    assert resp.status_code == 200
    assert "Chưa có tài liệu" in resp.json()["choices"][0]["message"]["content"]


def test_oversized_question_is_truncated(mock_rag):
    long_question = "a" * 20000  # ước lượng ~5000 token, vượt ngưỡng 1500
    resp = client.post(
        "/v1/chat/completions",
        json={
            "messages": [{"role": "user", "content": long_question}],
            "stream": False,
        },
        headers=AUTH_HEADER,
    )
    assert resp.status_code == 200
    sent_question = mock_rag.ask.call_args.kwargs["question"]
    assert len(sent_question) < len(long_question)
    assert len(sent_question) == 1500 * 4
