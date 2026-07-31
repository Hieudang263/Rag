"""
Multi-Query Service
===================
Khi câu hỏi phức tạp (≥ N từ), dùng LLM sinh 2-3 sub-query đơn giản hơn,
retrieve riêng từng sub-query rồi merge + deduplicate kết quả.

Contract:
  - ``should_expand(query)`` → True nếu câu ≥ WORD_THRESHOLD từ.
  - ``generate_sub_queries(query)`` → tuple(list[str], dict)
    gồm sub-query và token usage.
  - ``retrieve_and_merge(query, top_k)`` → (results, sub_queries_used, token_usage).
  - Deduplicate theo ``chunk_id``: nếu trùng → giữ bản score cao nhất.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed

from app.clients.qdrant_client import QdrantClient
from app.core.config import settings
from app.core.ollama_client import OllamaClient
from app.schemas.search import SearchResultItem
from app.services.embedding_service import OllamaEmbedder
from app.services.retriever import hybrid_retrieve
from app.services.sparse_encoder import SparseEncoder

logger = logging.getLogger(__name__)

# ── Prompt template cho việc sinh sub-query ──────────────────────────────────
_SUB_QUERY_PROMPT = """Bạn là trợ lý phân tích câu hỏi. \
Hãy chia câu hỏi phức tạp sau thành 2-3 câu hỏi con đơn giản hơn.
Mỗi câu hỏi con trên 1 dòng, không đánh số, không giải thích, \
không thêm bất kỳ ký tự nào khác.

Câu hỏi gốc: {query}

Các câu hỏi con:"""


class MultiQueryService:
    """Sinh sub-queries và merge kết quả tìm kiếm."""

    # Dùng chung 1 ThreadPoolExecutor cho toàn bộ ứng dụng
    # để tránh overhead khởi tạo liên tục
    _executor = ThreadPoolExecutor(max_workers=3)

    def __init__(self) -> None:
        self.embedder = OllamaEmbedder()
        self.client = QdrantClient()
        self.sparse_encoder = SparseEncoder()
        self.word_threshold = settings.multi_query_word_threshold

    # ── Public API ───────────────────────────────────────────────────────────

    def should_expand(self, query: str) -> bool:
        """Câu ≥ word_threshold từ mới cần expand thành sub-queries."""
        return len(query.split()) >= self.word_threshold

    def generate_sub_queries(self, query: str) -> tuple[list[str], dict]:
        """
        Gọi Ollama /api/generate để sinh 2-3 sub-query.

        Returns
        -------
        tuple: (list[str] sub_queries, dict token_usage)
        Fallback [query] nếu LLM trả rác hoặc gọi lỗi.
        """
        prompt = _SUB_QUERY_PROMPT.format(query=query)
        empty_usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}

        try:
            raw, token_usage = self._call_ollama_generate(prompt)
        except Exception:
            logger.exception("Multi-query generate failed → fallback query gốc")
            return [query], empty_usage

        sub_queries = self._parse_sub_queries(raw, query)
        logger.info(
            "Multi-query expand: '%s' → %d sub-queries: %s",
            query[:60],
            len(sub_queries),
            sub_queries,
        )
        return sub_queries, token_usage

    def retrieve_and_merge(
        self, query: str, top_k: int, allow_expand: bool = True
    ) -> tuple[list[SearchResultItem], list[str], dict]:
        """
        1. Kiểm tra should_expand(query) (bỏ qua nếu ``allow_expand=False``).
        2. Retrieve riêng từng sub-query (hoặc query gốc nếu không expand).
        3. Merge + deduplicate theo chunk_id.
        4. Sort giảm dần theo score, cắt top_k.

        ``allow_expand=False``: dùng cho model "Flash" (bỏ qua RAG Fusion để giảm
        độ trễ — không gọi thêm 1 lượt Ollama sinh sub-query, luôn retrieve 1 lần
        bằng đúng câu hỏi gốc).

        Returns
        -------
        (results, sub_queries_used, token_usage)
        """
        token_usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}

        if allow_expand and self.should_expand(query):
            raw_sq, tu = self.generate_sub_queries(query)
            token_usage = tu

            # Chống trùng lặp câu hỏi phụ giống hệt nhau hoặc
            # giống câu hỏi gốc bằng NFC Normalize
            seen = {unicodedata.normalize("NFC", query).strip().lower()}
            sub_queries = []
            for sq in raw_sq:
                norm = unicodedata.normalize("NFC", sq).strip().lower()
                if norm not in seen:
                    seen.add(norm)
                    sub_queries.append(sq)

            # Nếu LLM sinh ra các câu trùng hoàn toàn với câu gốc, fallback dùng câu gốc
            if not sub_queries:
                sub_queries = [query]
            # Nếu chỉ có 1 câu hỏi phụ hợp lệ, thêm câu gốc vào để tăng độ phủ
            elif len(sub_queries) == 1:
                sub_queries.append(query)
        else:
            sub_queries = [query]

        # Retrieve cho từng sub-query song song dùng class-level executor
        all_results: list[SearchResultItem] = []
        future_to_sq = {
            self._executor.submit(self._retrieve_single, sq, top_k): sq
            for sq in sub_queries
        }
        for future in as_completed(future_to_sq):
            sq = future_to_sq[future]
            try:
                results = future.result()
                all_results.extend(results)
            except Exception:
                logger.exception("Lỗi khi retrieve sub-query '%s'", sq)

        # Deduplicate + sort + cắt top_k
        deduped = self._deduplicate(all_results)
        final = deduped[:top_k]

        return final, sub_queries, token_usage

    # ── Private helpers ──────────────────────────────────────────────────────

    def _retrieve_single(self, query: str, top_k: int) -> list[SearchResultItem]:
        """Hybrid retrieve (dense + sparse BM25, RRF) cho 1 sub-query."""
        try:
            return hybrid_retrieve(
                self.client, self.embedder, self.sparse_encoder, query, top_k
            )
        except Exception:
            logger.exception("Retrieve failed for sub-query '%s'", query[:40])
            return []

    @staticmethod
    def _rank_score(item: SearchResultItem) -> float:
        """Điểm dùng để xếp hạng: RRF nếu có (hybrid), fallback cosine."""
        return item.metadata.get("rrf_score", item.score)

    def _deduplicate(self, results: list[SearchResultItem]) -> list[SearchResultItem]:
        """Deduplicate theo chunk_id, giữ bản có điểm xếp hạng (RRF) cao nhất,
        rồi sắp xếp giảm dần theo điểm xếp hạng."""
        seen: dict[str, SearchResultItem] = {}
        for item in results:
            cur = seen.get(item.chunk_id)
            if cur is None or self._rank_score(item) > self._rank_score(cur):
                seen[item.chunk_id] = item
        return sorted(seen.values(), key=self._rank_score, reverse=True)

    def _call_ollama_generate(self, prompt: str) -> tuple[str, dict]:
        """
        Gọi Ollama bằng OllamaClient dùng chung.
        """
        payload = {
            "model": settings.ollama_llm_model,
            "prompt": prompt,
            "stream": False,
        }

        data = OllamaClient.call_with_retry("/api/generate", payload)

        answer = data.get("response", "")
        prompt_tokens = data.get("prompt_eval_count", 0)
        completion_tokens = data.get("eval_count", 0)
        token_usage = {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
        }

        return answer, token_usage

    def _parse_sub_queries(self, raw: str, original_query: str) -> list[str]:
        """
        Parse output LLM thành list sub-queries hợp lệ.
        """
        lines = raw.strip().splitlines()
        valid: list[str] = []

        for line in lines:
            # Bỏ đánh số và bullet point bằng 1 biểu thức regex (Đã tối ưu)
            cleaned = re.sub(r"^\s*([\d]+[.)]|[-*•])\s*", "", line).strip()

            # Bỏ dòng quá ngắn hoặc chứa ký tự rác
            if len(cleaned.split()) < 3:
                continue
            # Bỏ dòng có vẻ là giải thích (chứa ":" ở đầu hoặc
            # bắt đầu bằng "Giải thích")
            if cleaned.lower().startswith(("giải thích", "lưu ý", "note")):
                continue

            valid.append(cleaned)
            if len(valid) >= 3:
                break

        if not valid:
            logger.warning(
                "LLM sub-query output rác, fallback query gốc. Raw: %s",
                raw[:200],
            )
            return [original_query]

        return valid
