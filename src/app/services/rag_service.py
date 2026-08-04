import asyncio
import logging
import math
import re
import time
from typing import Any

from app.clients.qdrant_client import QdrantClient
from app.core.config import settings
from app.core.http_client import HttpClientManager
from app.core.ollama_client import OllamaClient
from app.services.embedding_service import OllamaEmbedder
from app.services.evaluation_service import record_interaction
from app.services.multi_query_service import MultiQueryService
from app.services.reranker import apply_rerank
from app.services.semantic_cache_service import SemanticCacheService

logger = logging.getLogger(__name__)

MAX_CONTEXT_TOKENS = 3000
MIN_RESCUE_TOKENS = 200
EMPTY_INDEX_MESSAGE = "Chưa có tài liệu, vui lòng POST /ingest/run trước"

# OpenWebUI đặt tên file upload là "<uuid>_<tên gốc>.pdf". Cắt tiền tố đó đi khi
# HIỂN THỊ citation cho user (source_file trong Qdrant vẫn giữ nguyên để khớp key).
_UUID_PREFIX_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}_", re.IGNORECASE
)


def display_name(source_file: str) -> str:
    """Tên tài liệu dễ đọc cho citation: bỏ thư mục cha và tiền tố uuid của OpenWebUI.

    ``openwebui/8f3a1c2d-...-9b7e_bao-cao.pdf`` → ``bao-cao.pdf``
    """
    if not source_file:
        return "unknown"
    base = source_file.rsplit("/", 1)[-1]
    return _UUID_PREFIX_RE.sub("", base) or base


class RagService:
    def __init__(self):
        self.ollama_url = settings.ollama_url
        self.model_name = settings.ollama_llm_model
        self.top_k = settings.top_k
        self.timeout = settings.ollama_generate_timeout
        self.multi_query = MultiQueryService()

        self.system_prompt = (
            "Bạn là một trợ lý ảo chuyên gia RAG. Hãy trả lời câu hỏi của người dùng "
            "CHỈ DỰA VÀO các ngữ cảnh (context) được cung cấp bên dưới.\n"
            "QUY TẮC BẮT BUỘC:\n"
            "1. Tuyệt đối KHÔNG ĐƯỢC tự bịa đặt thông tin nằm ngoài ngữ cảnh (no hallucination).\n"
            "2. Nếu ngữ cảnh không chứa thông tin để trả lời, hãy nói rõ là bạn không tìm thấy trong tài liệu."
        )

    def _results_to_chunks(self, results: list) -> list[dict[str, Any]]:
        """
        Chuyển list[SearchResultItem] về dict dùng chung
        cho truncate_context/build_prompt.
        """
        return [
            {
                "chunk_id": r.chunk_id,
                "doc_id": r.doc_id,
                "source_file": r.source_file,
                "text": r.excerpt,
                "score": r.score,
            }
            for r in results
        ]

    async def _search_chunks(
        self, question: str, top_k: int, allow_expand: bool = True
    ) -> tuple[list[dict[str, Any]], list[str], dict]:
        """Sử dụng MultiQueryService để lấy kết quả (chạy trong threadpool)."""

        def _sync_search():
            results, sub_queries, token_usage = self.multi_query.retrieve_and_merge(
                question, top_k, allow_expand
            )
            return self._results_to_chunks(results), sub_queries, token_usage

        return await asyncio.to_thread(_sync_search)

    async def _embed_question(self, question: str) -> list[float]:
        """Embed câu hỏi để tra Semantic Response Cache (chạy trong threadpool).

        Đây là lượt gọi model EMBEDDING (rẻ), không phải lượt sinh text. Trả
        ``[]`` nếu lỗi — caller coi như cache miss và chạy pipeline bình thường.

        Tra cache là việc TUỲ CHỌN nên chạy với ngân sách chặt: 1 lượt gọi duy
        nhất (``max_retries=0``) và timeout ngắn. Nếu không thì khi Ollama sập,
        backoff mặc định (5 lần) cộng hàng chục giây vào MỌI câu hỏi — biến một
        tối ưu tốc độ thành nguyên nhân gây chậm.
        """

        def _sync_embed() -> list[float]:
            return OllamaEmbedder().embed(
                question,
                is_query=True,
                max_retries=0,
                timeout=settings.semantic_cache_embed_timeout,
            )

        try:
            return await asyncio.to_thread(_sync_embed)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Không embed được câu hỏi cho semantic cache: %s", exc)
            return []

    def _estimate_token_count(self, text: str) -> int:
        if not text:
            return 0
        return len(text) // 4

    def _trim_history(
        self,
        history: list[dict] | None,
        max_tokens: int = MAX_CONTEXT_TOKENS,
        reserve_ratio: float = 0.8,
    ) -> list[dict] | None:
        """Cắt history theo TOKEN (giữ lượt mới nhất), chừa >=60% budget cho chunk RAG.
        Cap theo SỐ MESSAGE (chat_window_size) là không đủ — 1 message đơn lẻ có thể
        dài hàng chục nghìn token."""
        if not history:
            return history
        budget = int(max_tokens * (1 - reserve_ratio))
        kept, used = [], 0
        for msg in reversed(history):
            t = self._estimate_token_count(msg.get("content", "")) + 5
            if used + t > budget:
                break
            kept.insert(0, msg)
            used += t
        if len(kept) < len(history):
            logger.warning(
                "Đã cắt %d message history vượt hạn mức token.",
                len(history) - len(kept),
            )
        return kept

    def truncate_context(
        self,
        chunks: list[dict[str, Any]],
        question: str,
        history: list[dict] | None = None,
        max_tokens: int = MAX_CONTEXT_TOKENS,
    ) -> tuple[list[dict[str, Any]], int]:

        base_prompt = (
            f"[System Prompt]\n{self.system_prompt}\n\n"
            f"[Context]\n\n\n"
            f"[History]\n\n\n"
            f"[User Question]\n{question}"
        )
        current_tokens = self._estimate_token_count(base_prompt)

        if history:
            for msg in history:
                current_tokens += self._estimate_token_count(msg.get("content", "")) + 5

        truncated_chunks = []
        for i, chunk in enumerate(chunks, 1):
            chunk_text = f"--- Nguồn {i} [{chunk['source_file']}] ---\n{chunk['text']}"
            delimiter_tokens = (
                self._estimate_token_count("\n\n") if truncated_chunks else 0
            )
            chunk_tokens = self._estimate_token_count(chunk_text) + delimiter_tokens

            if current_tokens + chunk_tokens > max_tokens:
                if not truncated_chunks:
                    room = max(max_tokens - current_tokens, MIN_RESCUE_TOKENS)
                    chunk = {**chunk, "text": chunk["text"][: room * 4]}
                    truncated_chunks.append(chunk)
                logger.warning(
                    "Context window limit reached. "
                    f"Truncating {len(chunks) - len(truncated_chunks)} chunks."
                )
                break

            truncated_chunks.append(chunk)
            current_tokens += chunk_tokens

        return truncated_chunks, current_tokens

    def build_prompt(
        self,
        chunks: list[dict[str, Any]],
        question: str,
        history: list[dict] | None = None,
    ) -> str:
        context_texts = []
        for i, c in enumerate(chunks, 1):
            context_texts.append(f"--- Nguồn {i} [{c['source_file']}] ---\n{c['text']}")

        context_str = (
            "\n\n".join(context_texts) if context_texts else "Không tìm thấy ngữ cảnh."
        )

        history_str = ""
        if history:
            h_lines = []
            for msg in history:
                role = {"user": "User", "assistant": "AI"}.get(
                    msg.get("role"), "System"
                )
                h_lines.append(f"{role}: {msg.get('content', '')}")
            history_str = "[History]\n" + "\n".join(h_lines) + "\n\n"

        prompt = (
            f"[System Prompt]\n{self.system_prompt}\n\n"
            f"[Context]\n{context_str}\n\n"
            f"{history_str}"
            f"[User Question]\n{question}"
        )
        return prompt

    @classmethod
    def _append_citations_footer(cls, answer: str, chunks: list[dict[str, Any]]) -> str:
        if not chunks:
            return answer

        if "📌 Trích dẫn" in answer or "Nguồn trích dẫn" in answer:
            return answer

        lines = ["\n\n---\n**📌 Trích dẫn đoạn văn bản từ tài liệu (Context Chunks):**"]
        for i, c in enumerate(chunks, 1):
            file_name = display_name(c.get("source_file", ""))
            score = round(cls._effective_score(c) * 100, 1)
            # 8 ký tự đầu của chunk_id là đủ để đối chiếu với dashboard Tab 2 /
            # Qdrant mà không làm rối dòng trích dẫn.
            chunk_ref = str(c.get("chunk_id", ""))[:8]
            text_snippet = c.get("text", "").strip().replace("\n", " ")
            if len(text_snippet) > 220:
                text_snippet = text_snippet[:220] + "..."
            meta = f"Độ khớp: `{score}%`"
            if chunk_ref:
                meta += f" · chunk `{chunk_ref}`"
            lines.append(f'{i}. **[{file_name}]** ({meta})\n   > *"{text_snippet}"*')

        return answer + "\n" + "\n".join(lines)

    @staticmethod
    def _effective_score(chunk: dict[str, Any]) -> float:
        """Điểm dùng cho guardrail & hiển thị.

        Cosine thô (``chunk["score"]``) về 0.0 với chunk chỉ khớp qua nhánh
        sparse/BM25 của hybrid search (không nằm trong dense prefetch) — dùng
        nó sẽ khiến guardrail chặn nhầm câu trả lời đúng tìm được qua từ khóa.
        Khi reranker đang bật, dùng sigmoid(rerank_score) — tín hiệu liên quan
        thật sự cuối cùng — thay vì cosine thô.
        """
        if settings.reranker_type != "none" and "rerank_score" in chunk:
            return 1.0 / (1.0 + math.exp(-chunk["rerank_score"]))
        return chunk.get("score", 0.0)

    @classmethod
    def _top_score(cls, chunks: list[dict[str, Any]]) -> float:
        return max((cls._effective_score(c) for c in chunks), default=0.0)

    @staticmethod
    def _min_score_threshold() -> float:
        return (
            settings.rag_min_rerank_score
            if settings.reranker_type != "none"
            else settings.rag_min_score
        )

    @classmethod
    def _build_sources(cls, chunks: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """3.2.1: mỗi source đủ 5 trường, excerpt là text GỐC của chunk (≤200),
        KHÔNG do LLM sinh. 3.2.2: sắp xếp giảm dần theo score."""
        sources = [
            {
                "source_file": c["source_file"],
                "doc_id": c.get("doc_id", ""),
                "chunk_id": c["chunk_id"],
                "score": round(cls._effective_score(c), 4),
                "excerpt": c.get("text", "")[:200],
            }
            for c in chunks
        ]
        sources.sort(key=lambda s: s["score"], reverse=True)
        return sources

    @staticmethod
    def _publish_rag_trace(
        question: str,
        sub_queries: list[str],
        top_score: float,
        sources: list[dict[str, Any]],
        answer: str,
        latency_ms: float,
        confidence: str,
        guardrail_blocked: bool = False,
        multi_query_used: bool = True,
        cache_hit: bool = False,
    ) -> None:
        try:
            import json

            from app.core.job_store import job_store

            trace_data = {
                "event_type": "rag_trace",
                "timestamp": time.time(),
                "user_prompt": question,
                "sub_queries": sub_queries,
                "top_score": round(top_score, 4),
                "guardrail_blocked": guardrail_blocked,
                "sources": sources,
                "answer": answer,
                "latency_ms": round(latency_ms, 2),
                "confidence": confidence,
                # Cấu hình THẬT của lượt chạy này — dashboard render breadcrumb theo
                # các field này thay vì hardcode, tránh hiển thị sai tên thành phần
                # (vd vẫn ghi "BGE Rerank" trong khi đang chạy Cohere).
                "reranker_type": settings.reranker_type,
                "reranker_model": (
                    settings.cohere_reranker_model
                    if settings.reranker_type == "cohere"
                    else settings.onnx_reranker_model
                ),
                "hybrid_enabled": settings.hybrid_enabled,
                "multi_query_used": multi_query_used,
                # True = trả lời lấy từ Semantic Response Cache, KHÔNG chạy
                # retrieval/rerank/sinh text. Dashboard Tab 2 hiển thị cờ này.
                "cache_hit": cache_hit,
            }
            payload = json.dumps(trace_data, ensure_ascii=False)
            job_store.redis.publish("pipeline_updates", payload)
            try:
                job_store.redis.lpush("hoibantron:rag_traces", payload)
                job_store.redis.ltrim("hoibantron:rag_traces", 0, 49)
            except Exception as e:
                logger.warning("Không thể lưu rag_trace vào Redis list: %s", e)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Lỗi phát RAG trace vào Redis: %s", exc)

    async def ask(
        self,
        question: str,
        history: list[dict] | None = None,
        top_k: int = 5,
        include_footer: bool = True,
        use_multi_query: bool = True,
        temperature: float | None = None,
        top_p: float | None = None,
    ) -> tuple[
        str, list[dict[str, Any]], float, str, dict[str, int], str, float, list[str]
    ]:
        """Trả lời câu hỏi bằng hybrid RAG.

        ``include_footer``: chèn khối markdown "📌 Trích dẫn" vào cuối ``answer``.
        Đặt ``False`` khi caller tự render citation từ ``sources`` trả về (vd
        OpenWebUI hiển thị badge nguồn native) để tránh hiện trích dẫn hai lần.
        ``use_multi_query``: bật RAG Fusion (multi-query expansion). Đặt ``False``
        cho model "Flash" — bỏ qua lượt gọi Ollama sinh sub-query, giảm độ trễ.
        ``temperature``/``top_p``: ``None`` = dùng mặc định Ollama (hành vi cũ,
        không đổi). Model "Pro" dùng temperature thấp hơn để bám tài liệu chặt
        hơn, giảm ảo giác/suy diễn ngoài ngữ cảnh.
        """
        guardrail_start_time = time.perf_counter()

        if QdrantClient().count_points() == 0:
            latency_ms = (time.perf_counter() - guardrail_start_time) * 1000.0
            answer = EMPTY_INDEX_MESSAGE
            self._publish_rag_trace(
                question=question,
                sub_queries=[],
                top_score=0.0,
                sources=[],
                answer=answer,
                latency_ms=latency_ms,
                confidence="no_data",
                guardrail_blocked=True,
                multi_query_used=use_multi_query,
            )
            return (
                answer,
                [],
                latency_ms,
                self.model_name,
                {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                "no_data",
                0.0,
                [],
            )

        # --- Semantic Response Cache ---
        # Đặt SAU guard "chưa có dữ liệu": không có tài liệu nào thì không cần
        # tốn một lượt embed để tra cache.
        # Chỉ áp dụng cho câu hỏi ĐỨNG MỘT MÌNH: khi có history, cùng một câu chữ
        # mang nghĩa khác nhau tuỳ ngữ cảnh hội thoại nên không được dùng chung.
        cacheable = settings.semantic_cache_enabled and not history
        cache = SemanticCacheService() if cacheable else None
        question_embedding: list[float] = []
        if cache is not None:
            question_embedding = await self._embed_question(question)
            cached = (
                cache.lookup(question_embedding, include_footer=include_footer)
                if question_embedding
                else None
            )
            if cached:
                latency_ms = (time.perf_counter() - guardrail_start_time) * 1000.0
                answer = cached.get("answer", "")
                sources = cached.get("sources", []) or []
                confidence = cached.get("confidence", "medium")
                cached_top_score = cached.get("top_score", 0.0)
                self._publish_rag_trace(
                    question=question,
                    sub_queries=[],
                    top_score=cached_top_score,
                    sources=sources,
                    answer=answer,
                    latency_ms=latency_ms,
                    confidence=confidence,
                    guardrail_blocked=False,
                    multi_query_used=False,
                    cache_hit=True,
                )
                return (
                    answer,
                    sources,
                    latency_ms,
                    self.model_name,
                    # Cache hit không tiêu tốn token sinh text nào.
                    {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                    confidence,
                    cached_top_score,
                    [],
                )

        retrieve_k = (
            settings.rerank_top_n if settings.reranker_type != "none" else top_k
        )
        chunks, sub_queries, mq_token_usage = await self._search_chunks(
            question, retrieve_k, allow_expand=use_multi_query
        )

        chunks = apply_rerank(question, chunks, top_k)

        top_score = self._top_score(chunks)
        min_score = self._min_score_threshold()
        if top_score < min_score:
            logger.info(f"Guardrail triggered: top_score={top_score} < {min_score}")
            latency_ms = (time.perf_counter() - guardrail_start_time) * 1000.0
            answer = (
                "Không tìm thấy thông tin đủ tin cậy trong tài liệu "
                "để trả lời câu hỏi của bạn."
            )
            self._publish_rag_trace(
                question=question,
                sub_queries=sub_queries,
                top_score=top_score,
                sources=[],
                answer=answer,
                latency_ms=latency_ms,
                confidence="low",
                guardrail_blocked=True,
                multi_query_used=use_multi_query,
            )
            return (
                answer,
                [],
                latency_ms,
                self.model_name,
                mq_token_usage,
                "low",
                top_score,
                sub_queries,
            )

        history = self._trim_history(history, max_tokens=MAX_CONTEXT_TOKENS)
        truncated_chunks, _ = self.truncate_context(
            chunks, question, history, max_tokens=MAX_CONTEXT_TOKENS
        )

        sources = self._build_sources(truncated_chunks)
        prompt = self.build_prompt(truncated_chunks, question, history)

        answer = ""
        token_usage = mq_token_usage.copy()
        payload = {"model": self.model_name, "prompt": prompt, "stream": False}
        options = {
            k: v
            for k, v in {"temperature": temperature, "top_p": top_p}.items()
            if v is not None
        }
        if options:
            payload["options"] = options

        try:
            client = HttpClientManager.get_client()
            api_start_time = time.perf_counter()
            response = await client.post(
                f"{self.ollama_url}/api/generate", json=payload, timeout=self.timeout
            )
            response.raise_for_status()
            api_end_time = time.perf_counter()

            data = response.json()
            raw_answer = data.get("response", "")
            answer = (
                self._append_citations_footer(raw_answer, truncated_chunks)
                if include_footer
                else raw_answer
            )

            prompt_eval_count = data.get("prompt_eval_count", 0)
            eval_count = data.get("eval_count", 0)

            token_usage["prompt_tokens"] = (
                token_usage.get("prompt_tokens", 0) + prompt_eval_count
            )
            token_usage["completion_tokens"] = (
                token_usage.get("completion_tokens", 0) + eval_count
            )
            token_usage["total_tokens"] = (
                token_usage.get("total_tokens", 0) + prompt_eval_count + eval_count
            )

        except Exception as e:
            logger.error(f"Error calling Ollama API: {e}")
            raise RuntimeError(f"Ollama generation failed: {e}") from e

        latency_ms = (
            (api_end_time - api_start_time) * 1000.0
            if "api_end_time" in locals()
            else (time.perf_counter() - guardrail_start_time) * 1000.0
        )
        confidence = "high" if top_score >= 0.8 else "medium"

        record_interaction(question, [c["text"] for c in truncated_chunks], answer)

        self._publish_rag_trace(
            question=question,
            sub_queries=sub_queries,
            top_score=top_score,
            sources=sources,
            answer=answer,
            latency_ms=latency_ms,
            confidence=confidence,
            guardrail_blocked=False,
            multi_query_used=use_multi_query,
            cache_hit=False,
        )

        # Lưu cache cho lượt sau. Chỉ tới được đây khi đã qua guardrail (câu trả
        # lời đủ tin cậy) — các nhánh "không có dữ liệu" / "điểm quá thấp" đều đã
        # return sớm ở trên, nên không bao giờ đóng băng một câu trả lời tồi.
        if cache is not None and question_embedding:
            cache.store(
                question=question,
                embedding=question_embedding,
                answer=answer,
                sources=sources,
                confidence=confidence,
                top_score=top_score,
                include_footer=include_footer,
            )

        return (
            answer,
            sources,
            latency_ms,
            self.model_name,
            token_usage,
            confidence,
            top_score,
            sub_queries,
        )

    def ask_stream(
        self,
        question: str,
        session_id: str | None = None,
        history: list[dict] | None = None,
        top_k: int = 5,
        use_multi_query: bool = True,
    ) -> Any:
        """
        Streaming pipeline: Trả về Generator yield các dòng Server-Sent Events (SSE).
        Sử dụng cho endpoint /rag/stream.

        ``use_multi_query``: bật RAG Fusion (multi-query expansion). Đặt ``False``
        cho model "Flash" — bỏ qua lượt gọi Ollama sinh sub-query, giảm độ trễ.
        """
        import json

        from app.services.memory_service import MemoryService

        start_time = time.perf_counter()

        retrieve_k = (
            settings.rerank_top_n if settings.reranker_type != "none" else top_k
        )
        results, sub_queries, mq_token_usage = self.multi_query.retrieve_and_merge(
            question, retrieve_k, use_multi_query
        )
        chunks = self._results_to_chunks(results)

        # Rerank (cross-encoder) → cắt còn top_k, TRƯỚC guardrail & prompt.
        chunks = apply_rerank(question, chunks, top_k)

        top_score = self._top_score(chunks)
        min_score = self._min_score_threshold()
        if top_score < min_score:
            logger.info(
                "Guardrail block: top_score %.4f < %.4f",
                top_score,
                min_score,
            )
            answer = "Tôi không tìm thấy thông tin này trong tài liệu."
            payload = {
                "content": answer,
                "is_final": True,
                "sources": [],
                "sub_queries": sub_queries,
            }
            yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
            if session_id:
                MemoryService().add_turn(session_id, question, answer)
            return

        history = self._trim_history(history, max_tokens=MAX_CONTEXT_TOKENS)
        truncated_chunks, _ = self.truncate_context(
            chunks, question, history, max_tokens=MAX_CONTEXT_TOKENS
        )
        sources = self._build_sources(truncated_chunks)
        prompt = self.build_prompt(truncated_chunks, question, history)

        payload = {
            "model": self.model_name,
            "prompt": prompt,
            "stream": True,
        }

        full_answer = []
        try:
            for chunk_data in OllamaClient.stream_generate(payload):
                response_text = chunk_data.get("response", "")
                full_answer.append(response_text)

                if chunk_data.get("done", False):
                    citations_footer = self._append_citations_footer(
                        "", truncated_chunks
                    )
                    if citations_footer:
                        full_answer.append(citations_footer)
                        footer_payload = {
                            "content": citations_footer,
                            "is_final": False,
                        }
                        yield f"data: {json.dumps(footer_payload, ensure_ascii=False)}\n\n"

                    prompt_tokens = chunk_data.get("prompt_eval_count", 0)
                    completion_tokens = chunk_data.get("eval_count", 0)
                    token_usage = {
                        "prompt_tokens": mq_token_usage.get("prompt_tokens", 0)
                        + prompt_tokens,
                        "completion_tokens": mq_token_usage.get("completion_tokens", 0)
                        + completion_tokens,
                        "total_tokens": mq_token_usage.get("total_tokens", 0)
                        + prompt_tokens
                        + completion_tokens,
                    }
                    latency_ms = (time.perf_counter() - start_time) * 1000.0

                    final_payload = {
                        "content": response_text,
                        "is_final": True,
                        "sources": sources,
                        "sub_queries": sub_queries,
                        "token_usage": token_usage,
                        "latency_ms": latency_ms,
                    }
                    yield f"data: {json.dumps(final_payload, ensure_ascii=False)}\n\n"

                    final_text = "".join(full_answer)
                    if session_id:
                        MemoryService().add_turn(session_id, question, final_text)
                    # Ghi ngầm lượt RAG cho RAG Triad (best-effort).
                    record_interaction(
                        question,
                        [c["text"] for c in truncated_chunks],
                        final_text,
                    )
                else:
                    chunk_payload = {
                        "content": response_text,
                        "is_final": False,
                    }
                    yield f"data: {json.dumps(chunk_payload, ensure_ascii=False)}\n\n"

        except Exception:
            logger.exception("RAG stream generate failed")
            yield (
                "data: "
                + json.dumps(
                    {
                        "content": "Lỗi kết nối AI",
                        "is_error": True,
                        "is_final": True,
                    },
                    ensure_ascii=False,
                )
                + "\n\n"
            )
