"""
Celery task: RAG Triad Evaluation định kỳ (chấm điểm ngầm).

Beat gọi ``run_rag_triad_eval`` mỗi ``EVAL_INTERVAL_SECONDS`` giây. Task lấy mẫu
các lượt RAG gần nhất trong buffer Redis, chấm 3 tiêu chí bằng LLM-judge, tổng
hợp trung bình và lưu lại (Redis + log) để giám sát — không ảnh hưởng luồng
trả lời người dùng.
"""

from __future__ import annotations

import logging

from app.core.celery_app import celery_app
from app.core.config import settings
from app.services.evaluation_service import run_evaluation_cycle

logger = logging.getLogger(__name__)


@celery_app.task(name="app.tasks.evaluation.run_rag_triad_eval")
def run_rag_triad_eval() -> dict:
    """Chạy 1 chu kỳ chấm điểm RAG Triad. Trả về bản tổng hợp."""
    if not settings.eval_enabled:
        logger.info("RAG Triad eval đang tắt (EVAL_ENABLED=false).")
        return {"skipped": True}

    result = run_evaluation_cycle()
    logger.info("RAG Triad eval hoàn tất: %s", result)
    return result
