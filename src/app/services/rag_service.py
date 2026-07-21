"""
RAG Service
===========
Orchestrate: retrieve chunks → build prompt → gọi LLM generate → trả câu trả lời.

Contract:
  - ``ask(question, history, top_k)`` → dict chứa answer, sources,
    sub_queries, latency_ms, token_usage, is_error.
  - System prompt nhấn mạnh CHỈ trả lời từ ngữ cảnh, chống hallucination.
  - Tổng context (chunks + history) bị cắt ≤ MAX_CONTEXT_CHARS để tránh tràn
    context window của LLM.
"""

from __future__ import annotations

import logging
import time

from app.core.config import settings
from app.core.ollama_client import OllamaClient
from app.schemas.search import SearchResultItem
from app.services.multi_query_service import MultiQueryService

logger = logging.getLogger(__name__)

MAX_CONTEXT_CHARS = 3000  # Giới hạn tổng context đưa vào prompt

_SYSTEM_PROMPT = """Bạn là trợ lý AI trả lời câu hỏi dựa trên \
tài liệu nội bộ của công ty.
Quy tắc quan trọng:
1. CHỈ trả lời dựa trên ngữ cảnh được cung cấp bên dưới. KHÔNG được bịa thông tin.
2. Nếu không tìm thấy thông tin liên quan trong ngữ cảnh, hãy trả lời: \
"Tôi không tìm thấy thông tin này trong tài liệu."
3. Trả lời bằng tiếng Việt, ngắn gọn, rõ ràng.
4. Nếu có thể, trích dẫn tên file nguồn trong câu trả lời."""


class RAGService:
    """Orchestrate: retrieve → prompt → LLM generate."""

    def __init__(self) -> None:
        self.multi_query = MultiQueryService()

    def ask(
        self,
        question: str,
        history: list[dict] | None = None,
        top_k: int = 5,
    ) -> dict:
        """
        Pipeline RAG đầy đủ:
        1. Đo thời gian latency toàn vòng đời.
        2. Multi-query retrieve + merge + dedup. Lấy token usage
           của khâu sinh câu hỏi phụ.
        3. Kiểm tra Guardrail chặn điểm thấp.
        4. Build prompt (system + context + history + question).
        5. Gọi Ollama generate bằng OllamaClient.
        6. Trả kết quả bao gồm token_usage tổng, latency_ms và cờ is_error.
        """
        start_time = time.perf_counter()

        # 2. Retrieve & lấy lượng token tiêu hao từ MultiQuery
        chunks, sub_queries, mq_token_usage = self.multi_query.retrieve_and_merge(
            question, top_k
        )

        # 3. Guardrail
        max_score = max((c.score for c in chunks), default=0.0)
        if max_score < settings.rag_min_score:
            logger.info(
                "Guardrail block: top_score %.4f < %.4f",
                max_score,
                settings.rag_min_score,
            )
            return {
                "answer": "Tôi không tìm thấy thông tin này trong tài liệu.",
                "sources": [],
                "sub_queries": sub_queries,
                "latency_ms": (time.perf_counter() - start_time) * 1000.0,
                "token_usage": mq_token_usage,
                "is_error": False,  # Trả lời bình thường hợp lệ
            }

        # 4. Build prompt
        prompt = self._build_prompt(question, chunks, history)

        # 5. Generate
        is_error = False
        try:
            answer, gen_token_usage = self._call_ollama_generate(prompt)
        except Exception:
            logger.exception("RAG generate failed")
            answer = (
                "Hệ thống AI đang xử lý quá nhiều yêu cầu, "
                "vui lòng thử lại sau ít phút."
            )
            gen_token_usage = {
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
            }
            is_error = True  # Đánh dấu lỗi hệ thống

        # Cộng dồn token của khâu Generate với token của khâu MultiQuery
        total_token_usage = {
            "prompt_tokens": mq_token_usage.get("prompt_tokens", 0)
            + gen_token_usage.get("prompt_tokens", 0),
            "completion_tokens": mq_token_usage.get("completion_tokens", 0)
            + gen_token_usage.get("completion_tokens", 0),
            "total_tokens": mq_token_usage.get("total_tokens", 0)
            + gen_token_usage.get("total_tokens", 0),
        }

        # 3.2.1: mỗi source đủ 5 trường, excerpt là text GỐC của chunk (≤200),
        # KHÔNG do LLM sinh. 3.2.2: sắp xếp giảm dần theo score.
        sources = [
            {
                "source_file": c.source_file,
                "doc_id": c.doc_id,
                "chunk_id": c.chunk_id,
                "score": round(c.score, 4),
                "excerpt": c.excerpt,
            }
            for c in chunks
        ]
        sources.sort(key=lambda s: s["score"], reverse=True)
        latency_ms = (time.perf_counter() - start_time) * 1000.0

        return {
            "answer": answer,
            "sources": sources,
            "sub_queries": sub_queries,
            "latency_ms": latency_ms,
            "token_usage": total_token_usage,
            "is_error": is_error,
        }

    def _build_prompt(
        self,
        question: str,
        chunks: list[SearchResultItem],
        history: list[dict] | None = None,
    ) -> str:
        """Ghép system prompt + context từ chunks + lịch sử hội thoại + câu hỏi."""
        base_len = len(_SYSTEM_PROMPT) + len(question) + 150
        budget = max(0, MAX_CONTEXT_CHARS - base_len)

        history_char_estimate = 0
        if history:
            for msg in reversed(history):
                content = msg.get("content", "")
                history_char_estimate += len(content) + 10
                if history_char_estimate >= 800:
                    history_char_estimate = 800
                    break

        reserved_for_history = history_char_estimate
        chunk_budget = budget - reserved_for_history

        chunk_parts = []
        if chunks:
            chunk_parts.append("--- Ngữ cảnh từ tài liệu ---")
            current_len = 0
            for i, chunk in enumerate(chunks, 1):
                entry = f"[{i}] ({chunk.source_file}): {chunk.excerpt}"
                if current_len + len(entry) > chunk_budget and current_len > 0:
                    break
                chunk_parts.append(entry)
                current_len += len(entry)
            chunk_parts.append("")
        else:
            chunk_parts.append(
                "--- Không tìm thấy ngữ cảnh liên quan trong tài liệu ---"
            )
            chunk_parts.append("")

        budget -= sum(len(p) for p in chunk_parts)

        history_parts = []
        if history:
            history_parts.append("--- Lịch sử hội thoại gần đây ---")
            current_len = 0
            valid_msgs = []
            for msg in reversed(history):
                role = msg.get("role", "")
                content = msg.get("content", "")
                role_label = "User" if role == "user" else "AI"
                entry = f"{role_label}: {content}"
                if current_len + len(entry) > budget and current_len > 0:
                    break
                valid_msgs.append(entry)
                current_len += len(entry)

            valid_msgs.reverse()
            history_parts.extend(valid_msgs)
            history_parts.append("")

        final_parts = (
            [_SYSTEM_PROMPT, ""]
            + chunk_parts
            + history_parts
            + ["--- Câu hỏi ---", question]
        )
        return "\n".join(final_parts)

    def _call_ollama_generate(self, prompt: str) -> tuple[str, dict]:
        """Gọi Ollama bằng OllamaClient."""
        payload = {
            "model": settings.model_name,
            "prompt": prompt,
            "stream": False,
        }

        data = OllamaClient.call_with_retry("/api/generate", payload)

        answer = data.get("response", "").strip()
        if not answer:
            answer = "Tôi không tìm thấy thông tin này trong tài liệu."

        prompt_tokens = data.get("prompt_eval_count", 0)
        completion_tokens = data.get("eval_count", 0)
        token_usage = {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
        }

        return answer, token_usage
