"""
Eval Router — RAG Triad Evaluation
==================================
- GET  /eval/rag-triad/latest : xem điểm tổng hợp gần nhất (do beat chấm ngầm).
- POST /eval/rag-triad/run     : chạy ngay 1 chu kỳ chấm mẫu từ buffer.
- POST /eval/rag-triad         : chấm on-demand 1 lượt (tự chạy RAG nếu thiếu answer).
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, status
from pydantic import BaseModel, Field

from app.services.evaluation_service import (
    evaluate_triad,
    get_history,
    get_latest,
    run_evaluation_cycle,
)
from app.services.rag_service import RagService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/eval", tags=["evaluation"])


class TriadRequest(BaseModel):
    question: str = Field(..., min_length=1, description="Câu hỏi cần đánh giá.")
    answer: str | None = Field(
        default=None, description="Câu trả lời. Bỏ trống → hệ thống tự chạy RAG."
    )
    contexts: list[str] | None = Field(
        default=None, description="Ngữ cảnh. Bỏ trống → lấy từ pipeline RAG."
    )


class TriadScore(BaseModel):
    context_relevance: float
    groundedness: float
    answer_relevance: float
    overall: float


@router.get(
    "/rag-triad/latest",
    status_code=status.HTTP_200_OK,
    summary="Điểm RAG Triad tổng hợp gần nhất (chấm ngầm định kỳ)",
)
def latest_triad() -> dict:
    result = get_latest()
    if result is None:
        return {
            "available": False,
            "note": "Chưa có kết quả — beat chưa chạy hoặc buffer rỗng.",
        }
    return {"available": True, **result}


@router.get(
    "/rag-triad/history",
    status_code=status.HTTP_200_OK,
    summary="Lịch sử điểm RAG Triad (cho chart xu hướng)",
)
def triad_history(limit: int = 100) -> dict:
    # Trả cũ→mới để chart vẽ theo thời gian tăng dần (get_history trả mới nhất trước).
    items = list(reversed(get_history(limit)))
    return {"count": len(items), "history": items}


@router.post(
    "/rag-triad/run",
    status_code=status.HTTP_200_OK,
    summary="Chạy ngay 1 chu kỳ chấm điểm mẫu từ buffer",
)
def run_triad_cycle() -> dict:
    return run_evaluation_cycle()


@router.post(
    "/rag-triad",
    response_model=TriadScore,
    status_code=status.HTTP_200_OK,
    summary="Chấm RAG Triad on-demand cho 1 câu hỏi",
)
async def evaluate_one(body: TriadRequest) -> TriadScore:
    question = body.question
    answer = body.answer
    contexts = body.contexts

    # Thiếu answer hoặc contexts → chạy RAG pipeline để lấy đủ dữ liệu chấm.
    if answer is None or contexts is None:
        rag = RagService()
        (
            gen_answer,
            sources,
            _latency,
            _model,
            _tokens,
            _conf,
            _top,
            _subq,
        ) = await rag.ask(question=question)
        answer = answer if answer is not None else gen_answer
        if contexts is None:
            contexts = [s.get("excerpt", "") for s in sources]

    scores = evaluate_triad(question, contexts or [], answer or "")
    return TriadScore(**scores)
