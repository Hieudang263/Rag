"""
Chat Router — POST /rag/chat & POST /rag/ask
==============================================
Endpoint chính cho tính năng hỏi đáp AI (RAG) có nhớ hội thoại.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, status
from pydantic import BaseModel, Field, field_validator

from app.core.config import settings
from app.services.memory_service import MemoryService
from app.services.rag_service import RagService

logger = logging.getLogger(__name__)

router = APIRouter(tags=["rag"])


# ── Request / Response schemas ───────────────────────────────────────────────


class ChatRequest(BaseModel):
    """Request body cho /rag/chat và /rag/ask."""

    session_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=128,
        pattern=r"^[a-zA-Z0-9_-]+$",
        description=(
            "ID phiên hội thoại. Nếu không truyền, hệ thống sẽ không lưu lịch sử."
        ),
    )
    question: str = Field(
        ...,
        min_length=1,
        description="Câu hỏi của người dùng.",
    )
    top_k: int | None = Field(
        default=None,
        gt=0,
        le=20,
        description="Số chunk tìm kiếm tối đa (mặc định TOP_K).",
    )

    @field_validator("question")
    @classmethod
    def question_must_not_be_empty(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Câu hỏi không được để trống hoặc chỉ chứa dấu cách.")
        return v


class SourceItem(BaseModel):
    """Thông tin nguồn trích dẫn (5 trường, excerpt là text gốc của chunk)."""

    source_file: str
    doc_id: str
    chunk_id: str
    score: float
    excerpt: str = Field(
        ...,
        max_length=200,
        description="Đoạn trích text GỐC của chunk (≤ 200 ký tự), không do LLM sinh.",
    )


class ChatResponse(BaseModel):
    """Response body cho /rag/chat."""

    session_id: str | None = Field(None, description="ID phiên hội thoại.")
    answer: str = Field(..., description="Câu trả lời từ AI.")
    sources: list[SourceItem] = Field(
        default_factory=list,
        description="Danh sách nguồn tài liệu được trích dẫn.",
    )
    sub_queries: list[str] = Field(
        default_factory=list,
        description="Các sub-query đã dùng (nếu câu hỏi phức tạp ≥ 10 từ).",
    )
    latency_ms: float = Field(
        default=0.0,
        description="Thời gian thực thi truy vấn (millisecond).",
    )
    model: str = Field(
        default="",
        description="Tên model LLM đã dùng để sinh câu trả lời.",
    )
    token_usage: dict = Field(
        default_factory=dict,
        description="Số lượng token đã dùng.",
    )
    confidence: str = Field(
        default="",
        description="Mức độ tin cậy: high / medium / low.",
    )
    top_score: float = Field(
        default=0.0,
        description="Điểm tương đồng cao nhất trong các chunk retrieve.",
    )


# ── Endpoint ─────────────────────────────────────────────────────────────────


@router.post(
    "/rag/ask",
    response_model=ChatResponse,
    status_code=status.HTTP_200_OK,
    operation_id="rag_ask",
    summary="Hỏi đáp AI nhanh (Không lưu lịch sử)",
)
@router.post(
    "/rag/chat",
    response_model=ChatResponse,
    status_code=status.HTTP_200_OK,
    operation_id="rag_chat_legacy",
    summary="Hỏi đáp AI với ngữ cảnh tài liệu (RAG) và nhớ hội thoại",
    description=(
        "Gửi câu hỏi kèm session_id. Hệ thống sẽ tìm kiếm tài liệu liên quan, "
        "kết hợp lịch sử hội thoại gần đây trong cùng session, rồi sinh câu trả lời "
        "bằng LLM. Session tự động hết hạn sau 30 phút không hoạt động."
    ),
)
async def rag_chat(body: ChatRequest) -> ChatResponse:
    """
    1. Lấy sliding window history từ Redis (nếu có session_id).
    2. RAG pipeline (async): retrieve + guardrail + build prompt + LLM generate.
    3. Lưu lượt hội thoại mới vào Redis (nếu có session_id).
    4. Trả ChatResponse.
    """
    memory = MemoryService()
    rag = RagService()

    effective_top_k = body.top_k if body.top_k is not None else settings.top_k

    # 1. Lấy lịch sử hội thoại (Chỉ khi có session_id để tránh lộ dữ liệu ẩn danh)
    history = None
    if body.session_id is not None:
        history = memory.get_window(body.session_id)

    # 2. RAG pipeline (RagService.ask là async, trả tuple 8 phần tử).
    #    Khi Ollama lỗi, ask() raise RuntimeError → xử lý graceful, không lưu Redis.
    is_error = False
    sources_raw: list[dict] = []
    token_usage: dict = {}
    latency_ms = 0.0
    model = settings.ollama_llm_model
    confidence = ""
    top_score = 0.0
    sub_queries: list[str] = []
    try:
        (
            answer,
            sources_raw,
            latency_ms,
            model,
            token_usage,
            confidence,
            top_score,
            sub_queries,
        ) = await rag.ask(
            question=body.question,
            history=history,
            top_k=effective_top_k,
            include_footer=False,
        )
    except RuntimeError:
        logger.exception("RAG generate failed")
        answer = (
            "Hệ thống AI đang xử lý quá nhiều yêu cầu, " "vui lòng thử lại sau ít phút."
        )
        is_error = True
        confidence = "error"

    # 3. Lưu lượt hội thoại mới (Chỉ lưu nếu có session_id,
    # có câu trả lời, và KHÔNG PHẢI lỗi hệ thống)
    if body.session_id is not None and answer and not is_error:
        memory.add_turn(body.session_id, body.question, answer)

    # 4. Build response
    sources = [
        SourceItem(
            source_file=s["source_file"],
            doc_id=s["doc_id"],
            chunk_id=s["chunk_id"],
            score=s["score"],
            excerpt=s["excerpt"],
        )
        for s in sources_raw
    ]

    return ChatResponse(
        session_id=body.session_id,
        answer=answer,
        sources=sources,
        sub_queries=sub_queries,
        latency_ms=latency_ms,
        model=model,
        token_usage=token_usage,
        confidence=confidence,
        top_score=top_score,
    )


@router.post(
    "/rag/stream",
    status_code=status.HTTP_200_OK,
    operation_id="rag_stream",
    summary="Hỏi đáp AI trả về luồng chữ (Server-Sent Events)",
    description=(
        "Giống hệt /rag/chat nhưng trả về luồng dữ liệu (stream) "
        "thay vì cục JSON, giúp UI hiển thị chữ nhảy từng từ một."
    ),
)
def rag_stream(body: ChatRequest):
    from fastapi.responses import StreamingResponse

    memory = MemoryService()
    rag = RagService()

    effective_top_k = body.top_k if body.top_k is not None else settings.top_k

    history = None
    if body.session_id is not None:
        history = memory.get_window(body.session_id)

    generator = rag.ask_stream(
        question=body.question,
        session_id=body.session_id,
        history=history,
        top_k=effective_top_k,
    )

    return StreamingResponse(generator, media_type="text/event-stream")


@router.get(
    "/rag/traces",
    status_code=status.HTTP_200_OK,
    operation_id="get_rag_traces",
    summary="Lấy danh sách các lịch sử truy vấn RAG gần đây (RAG traces)",
    description="Trả về danh sách tối đa 50 lượt RAG trace gần đây được lưu trong Redis.",
)
def get_rag_traces() -> dict:
    import json

    from app.core.job_store import job_store

    try:
        raw_traces = job_store.redis.lrange("hoibantron:rag_traces", 0, 49)
        traces = []
        for r in raw_traces:
            try:
                traces.append(json.loads(r))
            except Exception:
                continue
        return {"total": len(traces), "traces": traces}
    except Exception as exc:  # noqa: BLE001
        logger.warning("Lỗi khi đọc RAG traces từ Redis: %s", exc)
        return {"total": 0, "traces": []}


@router.delete(
    "/rag/traces",
    status_code=status.HTTP_200_OK,
    operation_id="delete_rag_traces",
    summary="Xóa toàn bộ lịch sử RAG traces",
    description="Xóa sạch danh sách RAG traces đã lưu trong Redis.",
)
def delete_rag_traces() -> dict:
    from app.core.job_store import job_store

    try:
        deleted = job_store.redis.delete("hoibantron:rag_traces")
        return {"status": "success", "deleted": deleted}
    except Exception as exc:  # noqa: BLE001
        logger.warning("Lỗi khi xóa RAG traces trong Redis: %s", exc)
        return {"status": "error", "message": str(exc)}

