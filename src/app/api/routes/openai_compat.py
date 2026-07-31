"""
OpenAI-Compatible Router – Hỗ trợ kết nối trực tiếp với OpenWebUI
==================================================================
Cung cấp các endpoint theo chuẩn OpenAI API (`/v1/models` và `/v1/chat/completions`)
để OpenWebUI có thể kết nối trực tiếp và nhận diện Hội Bàn Tròn RAG như một model AI.

Auth: Bearer token đơn giản (``OPENAI_COMPAT_API_KEY`` trong ``.env``) —
``/rag/chat``/``/rag/stream`` hiện KHÔNG có auth nào; endpoint này lộ diện
rộng hơn (UI dùng thường xuyên, có thể chạy từ máy khác) nên bắt buộc phải
xác thực. Rỗng trong ``.env`` = từ chối MỌI request (an toàn theo mặc định).
"""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
import time
from typing import Any

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    Header,
    HTTPException,
    UploadFile,
    status,
)
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.core.config import settings
from app.services.rag_service import RagService, display_name

logger = logging.getLogger(__name__)

router = APIRouter(tags=["openai-compatible"])

PRO_MODEL_ID = "alex-dang-pro"
PRO_MODEL_NAME = "Alex Dang Pro"
FLASH_MODEL_ID = "alex-dang-flash"
FLASH_MODEL_NAME = "Alex Dang Flash"

# Pro: temperature thấp hơn → bám tài liệu chặt hơn, giảm ảo giác/suy diễn ngoài
# ngữ cảnh; retrieve nhiều chunk hơn (top_k) → giảm bỏ sót thông tin liên quan.
# Flash: dùng settings.top_k (mặc định Ollama cho temperature — không truyền).
PRO_TEMPERATURE = 0.3
PRO_TOP_K = settings.top_k
FLASH_TOP_K = min(5, settings.top_k)

# Alias giữ tương thích ngược cho code/caller cũ còn tham chiếu MODEL_ID.
MODEL_ID = PRO_MODEL_ID
MODEL_NAME = PRO_MODEL_NAME


def _verify_api_key(authorization: str | None = Header(default=None)) -> None:
    """So khớp Bearer token với OPENAI_COMPAT_API_KEY. Rỗng trong .env = từ
    chối MỌI request (an toàn theo mặc định, không có "tắt auth" ngầm)."""
    expected = settings.openai_compat_api_key
    if not expected:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "OPENAI_COMPAT_API_KEY chưa được cấu hình trên server.",
        )
    token = ""
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    if not token or not secrets.compare_digest(token, expected):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "API key không hợp lệ.")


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


# Câu hỏi cuối vượt ngưỡng này bị cắt bớt trước khi ghép prompt — tự nó có thể
# ngốn hết ngân sách max_tokens=3000 của truncate_context() nếu để nguyên (hàm
# đó KHÔNG tự cắt phần question, chỉ cắt history/chunk).
MAX_QUESTION_TOKENS = 1500
_CHARS_PER_TOKEN_ESTIMATE = 4  # khớp RagService._estimate_token_count


def _content_to_text(content: Any) -> str:
    """Chuẩn hóa content về str — Open WebUI gửi list khi kèm ảnh/file (chuẩn
    multimodal OpenAI: ``[{"type":"text","text":...},{"type":"image_url",...}]``).
    RAG hiện tại không xử lý ảnh nên chỉ giữ phần text, bỏ qua phần khác (tránh
    ``AttributeError`` khi gặp list/dict thay vì str)."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(
            item.get("text", "")
            for item in content
            if isinstance(item, dict) and item.get("type") == "text"
        )
    return str(content) if content is not None else ""


def _split_question_and_history(
    messages: list[ChatCompletionMessage],
) -> tuple[str, list[dict]]:
    """Tách câu hỏi hiện tại (user message CUỐI) khỏi lịch sử hội thoại.

    Cắt history tại đúng vị trí user message cuối — dùng ``messages[:-1]`` sẽ đưa
    chính câu hỏi vào history khi message cuối không phải của user (vd OpenWebUI
    gửi kèm 1 system message ở cuối). Lịch sử được cắt còn ``chat_window_size``
    lượt gần nhất (tái dùng đúng hằng số đang giới hạn ``/rag/chat`` qua Redis)
    để tránh Open WebUI luôn gửi lại TOÀN BỘ hội thoại nuốt hết ngân sách token
    của ``truncate_context()`` trước khi có chunk RAG nào được thêm.
    """
    convo = [m for m in messages if m.role != "system"]
    user_indices = [i for i, m in enumerate(convo) if m.role == "user"]
    if not user_indices:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "messages phải có ít nhất 1 message với role='user'.",
        )
    last_user_idx = user_indices[-1]
    question = _content_to_text(convo[last_user_idx].content).strip()

    question_tokens = len(question) // _CHARS_PER_TOKEN_ESTIMATE
    if question_tokens > MAX_QUESTION_TOKENS:
        max_chars = MAX_QUESTION_TOKENS * _CHARS_PER_TOKEN_ESTIMATE
        logger.warning(
            "OpenAI-compat: question ước lượng %d token > ngưỡng %d — cắt còn "
            "%d ký tự.",
            question_tokens,
            MAX_QUESTION_TOKENS,
            max_chars,
        )
        question = question[:max_chars]

    prior = convo[:last_user_idx] + convo[last_user_idx + 1 :]
    max_messages = settings.chat_window_size * 2
    prior = prior[-max_messages:] if max_messages > 0 else []
    history = [
        {"role": m.role, "content": _content_to_text(m.content)}
        for m in prior
        if m.content
    ]
    return question, history


class ChatCompletionMessage(BaseModel):
    role: str = "user"
    # Any: Open WebUI gửi content dạng list khi kèm ảnh/file (chuẩn multimodal
    # OpenAI), không phải lúc nào cũng là str thuần.
    content: Any = None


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
    dependencies=[Depends(_verify_api_key)],
)
@router.get(
    "/models",
    status_code=status.HTTP_200_OK,
    summary="Danh sách AI models chuẩn OpenAI (không có /v1)",
    dependencies=[Depends(_verify_api_key)],
)
def list_models() -> dict[str, Any]:
    """Trả về danh sách model để OpenWebUI hiển thị trong menu chọn Model.

    2 model cùng pipeline RAG Hybrid, khác nhau ở RAG Fusion (multi-query
    expansion): Pro bật (chất lượng cao hơn, chậm hơn với câu hỏi phức tạp),
    Flash tắt (luôn 1 lượt retrieve, nhanh hơn — bỏ qua lượt gọi Ollama sinh
    sub-query)."""
    created = int(time.time())
    return {
        "object": "list",
        "data": [
            {
                "id": PRO_MODEL_ID,
                "object": "model",
                "created": created,
                "owned_by": "hoibantron-ai",
                "name": PRO_MODEL_NAME,
            },
            {
                "id": FLASH_MODEL_ID,
                "object": "model",
                "created": created,
                "owned_by": "hoibantron-ai",
                "name": FLASH_MODEL_NAME,
            },
        ],
    }


async def _stream_openai_response(question: str, history: list[dict], model_id: str):
    rag = RagService()
    created_ts = int(time.time())
    chunk_id = f"chatcmpl-{int(time.time() * 1000)}"
    is_pro = model_id != FLASH_MODEL_ID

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
            question=question,
            history=history,
            top_k=PRO_TOP_K if is_pro else FLASH_TOP_K,
            include_footer=False,
            use_multi_query=is_pro,
            temperature=PRO_TEMPERATURE if is_pro else None,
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
    dependencies=[Depends(_verify_api_key)],
)
@router.post(
    "/chat/completions",
    status_code=status.HTTP_200_OK,
    summary="Chat Completions chuẩn OpenAI API (không có /v1)",
    dependencies=[Depends(_verify_api_key)],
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
    is_pro = model_id != FLASH_MODEL_ID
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
            question=question,
            history=history,
            top_k=PRO_TOP_K if is_pro else FLASH_TOP_K,
            include_footer=False,
            use_multi_query=is_pro,
            temperature=PRO_TEMPERATURE if is_pro else None,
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
    dependencies=[Depends(_verify_api_key)],
)
@router.post(
    "/files",
    status_code=status.HTTP_200_OK,
    summary="Upload file chuẩn OpenAI API (không có /v1)",
    dependencies=[Depends(_verify_api_key)],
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
        logger.warning(
            "Auto-ingest file '%s' từ OpenWebUI có cảnh báo: %s", filename, exc
        )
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
