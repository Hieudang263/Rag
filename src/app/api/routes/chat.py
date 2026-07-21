"""
Chat Router — POST /rag/chat & POST /rag/ask
==============================================
Endpoint chính cho tính năng hỏi đáp AI (RAG) có nhớ hội thoại.
"""

from __future__ import annotations

from fastapi import APIRouter, status
from pydantic import BaseModel, Field, field_validator

from app.core.config import settings
from app.services.memory_service import MemoryService
from app.services.rag_service import RAGService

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
    token_usage: dict = Field(
        default_factory=dict,
        description="Số lượng token đã dùng.",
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
def rag_chat(body: ChatRequest) -> ChatResponse:
    """
    1. Lấy sliding window history từ Redis (nếu có session_id).
    2. RAG pipeline (Đồng bộ): retrieve + guardrail + build prompt + LLM generate.
    3. Lưu lượt hội thoại mới vào Redis (nếu có session_id).
    4. Trả ChatResponse.
    """
    memory = MemoryService()
    rag = RAGService()

    effective_top_k = body.top_k if body.top_k is not None else settings.top_k

    # 1. Lấy lịch sử hội thoại (Chỉ khi có session_id để tránh lộ dữ liệu ẩn danh)
    history = None
    if body.session_id is not None:
        history = memory.get_window(body.session_id)

    # 2. RAG pipeline (Synchronous để an toàn cho Event Loop)
    result = rag.ask(
        question=body.question,
        history=history,
        top_k=effective_top_k,
    )

    # 3. Lưu lượt hội thoại mới (Chỉ lưu nếu có session_id,
    # có câu trả lời, và KHÔNG PHẢI lỗi hệ thống)
    if (
        body.session_id is not None
        and result["answer"]
        and not result.get("is_error", False)
    ):
        memory.add_turn(body.session_id, body.question, result["answer"])

    # 4. Build response
    sources = [
        SourceItem(
            source_file=s["source_file"],
            doc_id=s["doc_id"],
            chunk_id=s["chunk_id"],
            score=s["score"],
            excerpt=s["excerpt"],
        )
        for s in result.get("sources", [])
    ]

    return ChatResponse(
        session_id=body.session_id,
        answer=result["answer"],
        sources=sources,
        sub_queries=result.get("sub_queries", []),
        latency_ms=result.get("latency_ms", 0.0),
        token_usage=result.get("token_usage", {}),
    )
