"""
RAG Router – hỏi đáp dựa trên tài liệu đã ingest.
"""

from __future__ import annotations

from fastapi import APIRouter, status

from app.controllers.rag_controller import ask
from app.core.config import settings
from app.schemas.rag import RagAskRequest, RagAskResponse

router = APIRouter(tags=["rag"])


@router.post(
    "/rag/ask",
    response_model=RagAskResponse,
    status_code=status.HTTP_200_OK,
    summary="Hỏi đáp dựa trên tài liệu đã ingest (RAG)",
    description=(
        "Retrieve context liên quan từ Qdrant rồi hỏi Ollama. Nếu chưa có tài liệu "
        "nào được index, trả về thông báo hướng dẫn thay vì gọi LLM."
    ),
)
def rag_ask(payload: RagAskRequest) -> RagAskResponse:
    effective_top_k = payload.top_k if payload.top_k is not None else settings.top_k
    return ask(question=payload.question, top_k=effective_top_k)