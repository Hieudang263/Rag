"""
Pluggable Reranker (Strategy Pattern)
=====================================
Xếp hạng lại (rerank) các chunk ứng viên từ Hybrid Search bằng cross-encoder,
để đưa những đoạn liên quan NHẤT lên đầu trước khi dựng prompt cho LLM.

Chiến lược (chọn qua ``RERANKER_TYPE``):
  - ``onnx``   : ONNXReranker  — cross-encoder chạy CPU local (fastembed/onnxruntime).
  - ``cohere`` : CohereReranker — gọi Cohere Rerank API (cohere.ClientV2).
  - ``none``   : NullReranker  — giữ nguyên thứ tự Hybrid RRF.

``RerankerFactory.create()`` khởi tạo strategy theo config và **graceful fallback**
về NullReranker nếu thiếu thư viện / lỗi API / lỗi mạng — pipeline không bao giờ
gãy vì reranker.

Interface chung: ``rerank(query, chunks, top_k) -> list[dict]`` với ``chunks`` là
list dict có khoá ``text`` (nội dung để chấm). Reranker gắn thêm khoá
``rerank_score`` và trả về ``top_k`` chunk đã sắp giảm dần theo điểm rerank.

Các import nặng (fastembed, cohere) được **lazy import** bên trong __init__ để
module này luôn import được kể cả khi chưa cài thư viện (thuận tiện cho unit test).
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod

from app.core.config import settings

logger = logging.getLogger(__name__)


class BaseReranker(ABC):
    """Interface chung cho mọi chiến lược rerank."""

    @abstractmethod
    def rerank(self, query: str, chunks: list[dict], top_k: int) -> list[dict]:
        """Trả về top_k chunk đã xếp hạng lại theo độ liên quan với ``query``."""
        raise NotImplementedError

    @staticmethod
    def _texts(chunks: list[dict]) -> list[str]:
        return [c.get("text", "") for c in chunks]


class NullReranker(BaseReranker):
    """Không rerank — giữ nguyên thứ tự Hybrid RRF, chỉ cắt top_k."""

    def rerank(self, query: str, chunks: list[dict], top_k: int) -> list[dict]:
        return chunks[:top_k]


class ONNXReranker(BaseReranker):
    """Cross-encoder ONNX chạy CPU local qua fastembed (RAM thấp, không cần GPU)."""

    def __init__(self, model_name: str | None = None) -> None:
        from fastembed.rerank.cross_encoder import TextCrossEncoder  # lazy

        self.model_name = model_name or settings.onnx_reranker_model
        self._encoder = TextCrossEncoder(model_name=self.model_name)
        logger.info("ONNXReranker sẵn sàng (model=%s)", self.model_name)

    def rerank(self, query: str, chunks: list[dict], top_k: int) -> list[dict]:
        if not chunks:
            return []
        scores = list(self._encoder.rerank(query, self._texts(chunks)))
        for chunk, score in zip(chunks, scores, strict=False):
            chunk["rerank_score"] = float(score)
        ranked = sorted(chunks, key=lambda c: c.get("rerank_score", 0.0), reverse=True)
        return ranked[:top_k]


class CohereReranker(BaseReranker):
    """Gọi Cohere Rerank API (chất lượng cao, cần COHERE_API_KEY + mạng)."""

    def __init__(
        self, api_key: str | None = None, model_name: str | None = None
    ) -> None:
        import cohere  # lazy

        key = api_key if api_key is not None else settings.cohere_api_key
        if not key or key.startswith("#"):
            raise ValueError(
                "COHERE_API_KEY trống — không khởi tạo được CohereReranker."
            )
        self.model_name = model_name or settings.cohere_reranker_model
        self._client = cohere.ClientV2(api_key=key)
        logger.info("CohereReranker sẵn sàng (model=%s)", self.model_name)

    def rerank(self, query: str, chunks: list[dict], top_k: int) -> list[dict]:
        if not chunks:
            return []
        documents = self._texts(chunks)
        resp = self._client.rerank(
            model=self.model_name,
            query=query,
            documents=documents,
            top_n=min(top_k, len(documents)),
        )
        ranked: list[dict] = []
        for item in resp.results:
            chunk = chunks[item.index]
            chunk["rerank_score"] = float(item.relevance_score)
            ranked.append(chunk)
        return ranked


class FallbackReranker(BaseReranker):
    """Thực thi primary_reranker, nếu lỗi runtime thì fallback sang secondary_reranker."""

    def __init__(self, primary: BaseReranker, secondary: BaseReranker) -> None:
        self.primary = primary
        self.secondary = secondary

    def rerank(self, query: str, chunks: list[dict], top_k: int) -> list[dict]:
        try:
            return self.primary.rerank(query, chunks, top_k)
        except Exception:
            logger.warning(
                "Primary reranker (%s) thất bại → fallback sang secondary reranker (%s)...",
                type(self.primary).__name__,
                type(self.secondary).__name__,
                exc_info=True,
            )
            try:
                return self.secondary.rerank(query, chunks, top_k)
            except Exception:
                logger.exception(
                    "Secondary reranker (%s) cũng thất bại → giữ nguyên thứ tự hybrid.",
                    type(self.secondary).__name__,
                )
                return chunks[:top_k]


class RerankerFactory:
    """Khởi tạo reranker theo ``settings.reranker_type`` với graceful multi-tier fallback."""

    @staticmethod
    def create(reranker_type: str | None = None) -> BaseReranker:
        rtype = (reranker_type or settings.reranker_type or "none").lower()

        if rtype == "none":
            return NullReranker()

        if rtype == "cohere":
            try:
                cohere_reranker = CohereReranker()
                try:
                    onnx_reranker = ONNXReranker()
                    return FallbackReranker(cohere_reranker, onnx_reranker)
                except Exception:
                    logger.warning(
                        "Không thể tạo ONNXReranker cho fallback tier 2 → chỉ dùng CohereReranker."
                    )
                    return cohere_reranker
            except Exception:
                logger.warning(
                    "Khởi tạo CohereReranker thất bại → fallback ONNXReranker."
                )
                try:
                    return ONNXReranker()
                except Exception:
                    logger.exception(
                        "Khởi tạo ONNXReranker cũng thất bại → fallback NullReranker."
                    )
                    return NullReranker()

        try:
            if rtype == "onnx":
                return ONNXReranker()
            logger.warning(
                "RERANKER_TYPE='%s' không hợp lệ → dùng NullReranker.", rtype
            )
        except Exception:
            logger.exception(
                "Khởi tạo reranker '%s' thất bại → fallback NullReranker.", rtype
            )
        return NullReranker()


# ── Singleton (cache trong 1 process để không load model mỗi request) ─────────
_reranker_singleton: BaseReranker | None = None


def get_reranker() -> BaseReranker:
    """Trả về reranker dùng chung (khởi tạo 1 lần theo config)."""
    global _reranker_singleton
    if _reranker_singleton is None:
        _reranker_singleton = RerankerFactory.create()
    return _reranker_singleton


def apply_rerank(query: str, chunks: list[dict], top_k: int) -> list[dict]:
    """Rerank an toàn: lỗi runtime (model/mạng) → fallback giữ nguyên top_k đầu."""
    reranker = get_reranker()
    try:
        return reranker.rerank(query, chunks, top_k)
    except Exception:
        logger.exception("Rerank runtime lỗi → fallback thứ tự hybrid.")
        return chunks[:top_k]
