"""
OpenAI-Compatible Router – Hỗ trợ kết nối trực tiếp với OpenWebUI
==================================================================
Cung cấp các endpoint theo chuẩn OpenAI API (`/v1/models` và `/v1/chat/completions`)
để OpenWebUI có thể kết nối trực tiếp và nhận diện Hội Bàn Tròn RAG như một model AI.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

from fastapi import APIRouter, File, Form, UploadFile, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.services.rag_service import RagService

logger = logging.getLogger(__name__)

router = APIRouter(tags=["openai-compatible"])

MODEL_ID = "hoibantron-rag-hybrid"
MODEL_NAME = "Hội Bàn Tròn RAG (Hybrid BM25 + RAG Fusion)"


class ChatCompletionMessage(BaseModel):
    role: str = "user"
    content: str = ""


class ChatCompletionRequest(BaseModel):
    model: str = Field(default=MODEL_ID, description="Tên model yêu cầu.")
    messages: list[ChatCompletionMessage] = Field(
        default_factory=list, description="Danh sách tin nhắn hội thoại."
    )
    stream: bool = Field(
        default=False, description="Có trả về luồng Server-Sent Events (SSE) không."
    )
    temperature: float | None = 0.7
    top_p: float | None = 1.0


@router.get(
    "/v1/models",
    status_code=status.HTTP_200_OK,
    summary="Danh sách AI models chuẩn OpenAI",
)
@router.get(
    "/models",
    status_code=status.HTTP_200_OK,
    summary="Danh sách AI models chuẩn OpenAI (không có /v1)",
)
def list_models() -> dict[str, Any]:
    """Trả về danh sách model để OpenWebUI hiển thị trong menu chọn Model."""
    return {
        "object": "list",
        "data": [
            {
                "id": MODEL_ID,
                "object": "model",
                "created": int(time.time()),
                "owned_by": "hoibantron-ai",
                "name": MODEL_NAME,
            }
        ],
    }


async def _stream_openai_response(question: str, history: list[dict], model_id: str):
    rag = RagService()
    created_ts = int(time.time())
    chunk_id = f"chatcmpl-{int(time.time() * 1000)}"

    try:
        (
            answer,
            sources_raw,
            latency_ms,
            model_used,
            token_usage,
            confidence,
            top_score,
            sub_queries,
        ) = await rag.ask(question=question, history=history)
    except Exception as e:
        logger.error(f"Error in OpenAI stream generator: {e}", exc_info=True)
        answer = "Hệ thống RAG đang xử lý quá tải hoặc gặp lỗi, vui lòng thử lại sau."

    # Initial role chunk
    init_chunk = {
        "id": chunk_id,
        "object": "chat.completion.chunk",
        "created": created_ts,
        "model": model_id,
        "choices": [
            {"index": 0, "delta": {"role": "assistant"}, "finish_reason": None}
        ],
    }
    yield f"data: {json.dumps(init_chunk, ensure_ascii=False)}\n\n"

    # Stream content word by word
    words = answer.split(" ")
    for i, word in enumerate(words):
        token = word if i == 0 else " " + word
        delta_chunk = {
            "id": chunk_id,
            "object": "chat.completion.chunk",
            "created": created_ts,
            "model": model_id,
            "choices": [
                {"index": 0, "delta": {"content": token}, "finish_reason": None}
            ],
        }
        yield f"data: {json.dumps(delta_chunk, ensure_ascii=False)}\n\n"
        await asyncio.sleep(0.01)

    # Finish chunk
    end_chunk = {
        "id": chunk_id,
        "object": "chat.completion.chunk",
        "created": created_ts,
        "model": model_id,
        "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
    }
    yield f"data: {json.dumps(end_chunk, ensure_ascii=False)}\n\n"
    yield "data: [DONE]\n\n"


@router.post(
    "/v1/chat/completions",
    status_code=status.HTTP_200_OK,
    summary="Chat Completions chuẩn OpenAI API cho OpenWebUI",
)
@router.post(
    "/chat/completions",
    status_code=status.HTTP_200_OK,
    summary="Chat Completions chuẩn OpenAI API (không có /v1)",
)
async def chat_completions(request: ChatCompletionRequest):
    """
    Endpoint chuẩn OpenAI-compatible cho phép OpenWebUI gửi tin nhắn
    và nhận câu trả lời từ hệ thống Hybrid RAG của Hội Bàn Tròn.
    """
    messages = request.messages
    if not messages:
        question = "Xin chào"
        history = []
    else:
        # Lấy câu hỏi cuối cùng của user
        user_messages = [m for m in messages if m.role == "user"]
        question = user_messages[-1].content if user_messages else messages[-1].content
        # Các tin nhắn trước làm lịch sử
        history = [
            {"role": m.role, "content": m.content} for m in messages[:-1] if m.content
        ]

    model_id = request.model or MODEL_ID

    if request.stream:
        generator = _stream_openai_response(
            question=question, history=history, model_id=model_id
        )
        return StreamingResponse(generator, media_type="text/event-stream")

    # Xử lý Non-streaming
    rag = RagService()
    try:
        (
            answer,
            sources_raw,
            latency_ms,
            model_used,
            token_usage,
            confidence,
            top_score,
            sub_queries,
        ) = await rag.ask(question=question, history=history)
    except Exception as e:
        logger.error(f"Error in OpenAI completions endpoint: {e}", exc_info=True)
        answer = "Hệ thống RAG đang xử lý quá tải hoặc gặp lỗi, vui lòng thử lại sau."
        token_usage = {}

    return {
        "id": f"chatcmpl-{int(time.time() * 1000)}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model_id,
        "choices": [
            {
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": answer,
                },
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": token_usage.get("prompt_tokens", 0),
            "completion_tokens": token_usage.get("completion_tokens", 0),
            "total_tokens": token_usage.get("total_tokens", 0),
        },
    }


@router.post(
    "/v1/files",
    status_code=status.HTTP_200_OK,
    summary="Upload file chuẩn OpenAI API (dành cho OpenWebUI)",
)
@router.post(
    "/files",
    status_code=status.HTTP_200_OK,
    summary="Upload file chuẩn OpenAI API (không có /v1)",
)
async def upload_file_openai(
    file: UploadFile = File(...),
    purpose: str = Form(default="assistants"),
) -> dict[str, Any]:
    """Tự động nhận file đính kèm từ OpenWebUI, lưu vào data/inbox/manual và nạp vào Qdrant."""
    from pathlib import Path

    from fastapi import HTTPException

    from app.core.config import settings
    from app.services.ingestion_dispatch import start_batch_ingestion

    filename = file.filename or f"upload_{int(time.time())}.txt"
    inbox_dir = Path(settings.ingest_folder) / "manual"
    inbox_dir.mkdir(parents=True, exist_ok=True)

    dest_path = inbox_dir / filename
    content = await file.read()
    dest_path.write_bytes(content)

    rel_source = f"manual/{filename}"
    try:
        await start_batch_ingestion([rel_source])
    except Exception as exc:  # noqa: BLE001
        logger.warning("Auto-ingest file '%s' từ OpenWebUI có cảnh báo: %s", filename, exc)

    return {
        "id": f"file-{int(time.time() * 1000)}",
        "object": "file",
        "bytes": len(content),
        "created_at": int(time.time()),
        "filename": filename,
        "purpose": purpose,
        "status": "processed",
    }

