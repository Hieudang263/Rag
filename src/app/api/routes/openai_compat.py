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

from app.core.config import settings
from app.services.rag_service import RagService, display_name

logger = logging.getLogger(__name__)

router = APIRouter(tags=["openai-compatible"])

MODEL_ID = "hoibantron-rag-hybrid"
MODEL_NAME = "Hội Bàn Tròn RAG (Hybrid BM25 + RAG Fusion)"


def _to_openwebui_sources(sources_raw: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Chuyển sources của RagService sang shape citation mà OpenWebUI render được.

    OpenWebUI gom các entry này thành badge nguồn bấm-xem-được dưới câu trả lời.
    Mỗi entry là 1 chunk (không gộp theo file) để user thấy đúng đoạn văn bản đã
    được dùng làm ngữ cảnh, kèm ``chunk_id`` đối chiếu với dashboard Tab 2.
    """
    citations: list[dict[str, Any]] = []
    for s in sources_raw or []:
        source_file = s.get("source_file", "")
        citations.append(
            {
                "source": {
                    "name": display_name(source_file),
                    "id": s.get("doc_id", "") or source_file,
                },
                "document": [s.get("excerpt", "")],
                "metadata": [
                    {
                        "source": source_file,
                        "doc_id": s.get("doc_id", ""),
                        "chunk_id": s.get("chunk_id", ""),
                        "score": s.get("score", 0.0),
                    }
                ],
                "distances": [s.get("score", 0.0)],
            }
        )
    return citations


def _split_question_and_history(
    messages: list["ChatCompletionMessage"],
) -> tuple[str, list[dict]]:
    """Tách câu hỏi hiện tại (user message CUỐI) khỏi lịch sử hội thoại.

    Cắt history tại đúng vị trí user message cuối — dùng ``messages[:-1]`` sẽ đưa
    chính câu hỏi vào history khi message cuối không phải của user (vd OpenWebUI
    gửi kèm 1 system message ở cuối).
    """
    if not messages:
        return "Xin chào", []

    last_user_idx = next(
        (i for i in range(len(messages) - 1, -1, -1) if messages[i].role == "user"),
        None,
    )
    if last_user_idx is None:
        return messages[-1].content, [
            {"role": m.role, "content": m.content} for m in messages[:-1] if m.content
        ]

    question = messages[last_user_idx].content
    history = [
        {"role": m.role, "content": m.content}
        for m in messages[:last_user_idx]
        if m.content
    ]
    return question, history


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

    sources_raw: list[dict[str, Any]] = []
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
        ) = await rag.ask(
            question=question, history=history, top_k=settings.top_k
        )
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

    # Citation chunk — phát TRƯỚC nội dung để OpenWebUI gắn badge nguồn vào
    # message ngay từ đầu. Gửi cả "sources" (bản mới) lẫn "citations" (alias cũ)
    # vì các phiên bản OpenWebUI đọc key khác nhau; bản không hiểu sẽ bỏ qua
    # chunk này vì "choices" rỗng.
    if sources_raw:
        citations = _to_openwebui_sources(sources_raw)
        source_chunk = {
            "id": chunk_id,
            "object": "chat.completion.chunk",
            "created": created_ts,
            "model": model_id,
            "choices": [],
            "sources": citations,
            "citations": citations,
        }
        yield f"data: {json.dumps(source_chunk, ensure_ascii=False)}\n\n"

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
    question, history = _split_question_and_history(request.messages)
    model_id = request.model or MODEL_ID

    if request.stream:
        generator = _stream_openai_response(
            question=question, history=history, model_id=model_id
        )
        return StreamingResponse(generator, media_type="text/event-stream")

    # Xử lý Non-streaming
    rag = RagService()
    sources_raw: list[dict[str, Any]] = []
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
        ) = await rag.ask(
            question=question, history=history, top_k=settings.top_k
        )
    except Exception as e:
        logger.error(f"Error in OpenAI completions endpoint: {e}", exc_info=True)
        answer = "Hệ thống RAG đang xử lý quá tải hoặc gặp lỗi, vui lòng thử lại sau."
        token_usage = {}

    citations = _to_openwebui_sources(sources_raw)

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
        # Trường ngoài chuẩn OpenAI: OpenWebUI dùng để render badge nguồn. Client
        # chuẩn OpenAI bỏ qua field lạ nên an toàn. Gửi cả 2 tên key vì các
        # phiên bản OpenWebUI đọc khác nhau.
        "sources": citations,
        "citations": citations,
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
    """Nhận file qua API chuẩn OpenAI, lưu vào data/inbox/manual và nạp vào Qdrant.

    Lưu ý: OpenWebUI KHÔNG tự gọi endpoint này khi user kéo-thả file vào khung
    chat — nó ghi thẳng vào thư mục uploads của chính nó (đã được bind-mount sang
    ``data/inbox/openwebui`` trong docker-compose, xem docs). Endpoint này dành cho
    client gọi API thủ công / script.
    """
    from pathlib import Path

    from app.services.ingestion_dispatch import start_batch_ingestion

    # Chỉ lấy phần tên file: tên do client cung cấp có thể chứa "../" để ghi đè
    # file ngoài thư mục inbox.
    raw_name = file.filename or f"upload_{int(time.time())}.txt"
    filename = Path(raw_name).name or f"upload_{int(time.time())}.txt"

    inbox_dir = Path(settings.ingest_folder) / "manual"
    inbox_dir.mkdir(parents=True, exist_ok=True)

    dest_path = inbox_dir / filename
    content = await file.read()
    dest_path.write_bytes(content)

    rel_source = f"manual/{filename}"
    ingest_status = "processed"
    try:
        await start_batch_ingestion([rel_source])
    except Exception as exc:  # noqa: BLE001
        logger.warning("Auto-ingest file '%s' từ OpenWebUI có cảnh báo: %s", filename, exc)
        # File đã lưu trên đĩa nhưng CHƯA vào Qdrant — không báo "processed",
        # nếu không client tưởng đã hỏi được về nội dung file này ngay.
        ingest_status = "error"

    return {
        "id": f"file-{int(time.time() * 1000)}",
        "object": "file",
        "bytes": len(content),
        "created_at": int(time.time()),
        "filename": filename,
        "purpose": purpose,
        "status": ingest_status,
    }

