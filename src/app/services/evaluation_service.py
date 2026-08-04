"""
RAG Triad Evaluation (LLM-as-a-judge)
=====================================
Chấm điểm chất lượng RAG theo bộ 3 tiêu chí kinh điển (TruLens RAG Triad):

  1. Context Relevance  — ngữ cảnh truy hồi có liên quan tới câu hỏi không?
  2. Groundedness       — câu trả lời có bám sát ngữ cảnh (không bịa) không?
  3. Answer Relevance   — câu trả lời có trực tiếp giải đáp câu hỏi không?

Mỗi tiêu chí được một LLM-judge (llama3.2) chấm 0–10 rồi chuẩn hoá về [0,1].

Ngoài ra module quản lý một *buffer* các lượt RAG gần nhất trên Redis để tác vụ
định kỳ (Celery beat) lấy mẫu chấm điểm ngầm — không chặn luồng trả lời người dùng.
"""

from __future__ import annotations

import json
import logging
import re
import time

from app.core.config import settings
from app.core.ollama_client import OllamaClient
from app.services.memory_service import _get_redis_client

logger = logging.getLogger(__name__)

# Khoá Redis
BUFFER_KEY = "rag:eval:buffer"  # list các lượt RAG gần nhất (JSON)
LATEST_KEY = "rag:eval:latest"  # kết quả chấm điểm tổng hợp gần nhất (JSON)
HISTORY_KEY = "rag:eval:history"  # list kết quả từng chu kỳ (JSON) cho chart xu hướng
HISTORY_MAXLEN = 100  # giữ 100 điểm chấm gần nhất (đủ vẽ đường xu hướng)

_MAX_CONTEXT_CHARS = 2000  # cắt ngữ cảnh khi đưa vào prompt judge

# ── Prompt template cho judge (chấm 0–10, chỉ trả về con số) ──────────────────
_CTX_RELEVANCE_PROMPT = """Bạn là giám khảo đánh giá hệ thống hỏi đáp.
Cho CÂU HỎI và NGỮ CẢNH được truy hồi. Ngữ cảnh có liên quan và hữu ích để trả \
lời câu hỏi ở mức nào?
Chấm điểm từ 0 (hoàn toàn không liên quan) đến 10 (rất liên quan).
CHỈ trả về DUY NHẤT một con số.

CÂU HỎI: {question}

NGỮ CẢNH:
{context}

Điểm (0-10):"""

_GROUNDEDNESS_PROMPT = """Bạn là giám khảo đánh giá tính trung thực.
Cho NGỮ CẢNH và CÂU TRẢ LỜI. Câu trả lời có được suy ra HOÀN TOÀN từ ngữ cảnh \
không (không bịa thêm thông tin ngoài ngữ cảnh)?
Chấm 0 (bịa hoàn toàn) đến 10 (bám sát ngữ cảnh tuyệt đối).
CHỈ trả về DUY NHẤT một con số.

NGỮ CẢNH:
{context}

CÂU TRẢ LỜI: {answer}

Điểm (0-10):"""

_ANSWER_RELEVANCE_PROMPT = """Bạn là giám khảo đánh giá mức độ liên quan.
Cho CÂU HỎI và CÂU TRẢ LỜI. Câu trả lời có trực tiếp và đầy đủ giải đáp câu hỏi \
không?
Chấm 0 (lạc đề) đến 10 (giải đáp trọn vẹn).
CHỈ trả về DUY NHẤT một con số.

CÂU HỎI: {question}

CÂU TRẢ LỜI: {answer}

Điểm (0-10):"""


def _parse_score(raw: str) -> float:
    """Trích số đầu tiên trong output, kẹp về [0,10] rồi chuẩn hoá về [0,1]."""
    match = re.search(r"\d+(?:[.,]\d+)?", raw or "")
    if not match:
        return 0.0
    value = float(match.group(0).replace(",", "."))
    value = max(0.0, min(10.0, value))
    return round(value / 10.0, 4)


def _judge(prompt: str) -> float:
    """Gọi LLM-judge và trả về điểm [0,1]. Lỗi → 0.0 (đánh dấu không chấm được)."""
    payload = {
        "model": settings.ollama_llm_model,
        "prompt": prompt,
        "stream": False,
        "options": {"temperature": 0.0},
    }
    try:
        data = OllamaClient.call_with_retry("/api/generate", payload)
        return _parse_score(data.get("response", ""))
    except Exception:
        logger.exception("LLM-judge lỗi khi chấm điểm.")
        return 0.0


def evaluate_triad(question: str, contexts: list[str], answer: str) -> dict:
    """
    Chấm RAG Triad cho 1 lượt (question, contexts, answer).

    Returns
    -------
    dict: context_relevance, groundedness, answer_relevance, overall (đều [0,1]).
    """
    context_str = "\n\n".join(contexts)[:_MAX_CONTEXT_CHARS] if contexts else ""

    context_relevance = _judge(
        _CTX_RELEVANCE_PROMPT.format(question=question, context=context_str)
    )
    groundedness = _judge(
        _GROUNDEDNESS_PROMPT.format(context=context_str, answer=answer)
    )
    answer_relevance = _judge(
        _ANSWER_RELEVANCE_PROMPT.format(question=question, answer=answer)
    )

    overall = round((context_relevance + groundedness + answer_relevance) / 3.0, 4)
    return {
        "context_relevance": context_relevance,
        "groundedness": groundedness,
        "answer_relevance": answer_relevance,
        "overall": overall,
    }


# ── Buffer các lượt RAG (best-effort, không bao giờ làm gãy luồng chính) ──────


def record_interaction(question: str, contexts: list[str], answer: str) -> None:
    """Đẩy 1 lượt RAG vào buffer Redis để chấm điểm ngầm sau. Nuốt mọi lỗi."""
    if not settings.eval_enabled:
        return
    try:
        entry = json.dumps(
            {
                "question": question,
                "contexts": contexts,
                "answer": answer,
                "ts": time.time(),
            },
            ensure_ascii=False,
        )
        client = _get_redis_client()
        pipe = client.pipeline()
        pipe.lpush(BUFFER_KEY, entry)
        pipe.ltrim(BUFFER_KEY, 0, settings.eval_buffer_maxlen - 1)
        pipe.execute()
    except Exception:
        logger.warning("Không ghi được interaction vào buffer eval.", exc_info=True)


def sample_interactions(n: int) -> list[dict]:
    """Lấy n lượt RAG gần nhất từ buffer."""
    try:
        client = _get_redis_client()
        raw = client.lrange(BUFFER_KEY, 0, n - 1)
        return [json.loads(r) for r in raw]
    except Exception:
        logger.exception("Không đọc được buffer eval.")
        return []


def store_latest(result: dict) -> None:
    """Lưu kết quả chấm điểm gần nhất + nối vào lịch sử (cho chart xu hướng)."""
    try:
        client = _get_redis_client()
        payload = json.dumps(result, ensure_ascii=False)
        client.set(LATEST_KEY, payload)
        # Chỉ nối vào lịch sử khi có điểm thật (bỏ qua chu kỳ buffer rỗng) — chart
        # xu hướng không nên có điểm None làm gãy đường.
        if result.get("overall") is not None:
            pipe = client.pipeline()
            pipe.lpush(HISTORY_KEY, payload)
            pipe.ltrim(HISTORY_KEY, 0, HISTORY_MAXLEN - 1)
            pipe.execute()
    except Exception:
        logger.exception("Không lưu được kết quả eval gần nhất.")


def get_history(limit: int = HISTORY_MAXLEN) -> list[dict]:
    """Lịch sử điểm RAG Triad, mới nhất trước (cho chart xu hướng)."""
    try:
        raw = _get_redis_client().lrange(HISTORY_KEY, 0, max(0, limit - 1))
        return [json.loads(r) for r in raw]
    except Exception:
        logger.exception("Không đọc được lịch sử eval.")
        return []


def get_latest() -> dict | None:
    """Đọc kết quả chấm điểm tổng hợp gần nhất (None nếu chưa có)."""
    try:
        raw = _get_redis_client().get(LATEST_KEY)
        return json.loads(raw) if raw else None
    except Exception:
        logger.exception("Không đọc được kết quả eval gần nhất.")
        return None


def run_evaluation_cycle(sample_size: int | None = None) -> dict:
    """
    Một chu kỳ chấm điểm: lấy mẫu buffer → chấm triad từng lượt → tổng hợp trung
    bình → lưu latest. Trả về bản tổng hợp (dùng cho cả beat lẫn endpoint).
    """
    n = sample_size or settings.eval_sample_size
    samples = sample_interactions(n)

    if not samples:
        result = {
            "sampled": 0,
            "context_relevance": None,
            "groundedness": None,
            "answer_relevance": None,
            "overall": None,
            "evaluated_at": time.time(),
            "note": "Chưa có lượt RAG nào trong buffer để chấm.",
        }
        store_latest(result)
        return result

    scores = [
        evaluate_triad(s["question"], s.get("contexts", []), s["answer"])
        for s in samples
    ]

    def _avg(key: str) -> float:
        return round(sum(x[key] for x in scores) / len(scores), 4)

    result = {
        "sampled": len(scores),
        "context_relevance": _avg("context_relevance"),
        "groundedness": _avg("groundedness"),
        "answer_relevance": _avg("answer_relevance"),
        "overall": _avg("overall"),
        "evaluated_at": time.time(),
    }
    store_latest(result)
    logger.info(
        "RAG Triad eval: n=%d overall=%.3f (ctx=%.3f ground=%.3f ans=%.3f)",
        result["sampled"],
        result["overall"],
        result["context_relevance"],
        result["groundedness"],
        result["answer_relevance"],
    )
    return result
