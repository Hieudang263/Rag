"""
Semantic Response Cache
=======================
Cache câu trả lời RAG theo ĐỘ TƯƠNG ĐỒNG NGỮ NGHĨA của câu hỏi (cosine), không
phải khớp chuỗi y hệt — "Công ty làm về gì?" và "Công ty hoạt động lĩnh vực
nào?" dùng chung một câu trả lời đã có.

MỤC ĐÍCH — GIẢM TẢI, không phải thêm tải:
  Một cache hit bỏ qua toàn bộ phần đắt nhất của pipeline: multi-query expansion
  (1 lượt gọi Ollama sinh sub-query), hybrid retrieval, rerank, và lượt gọi
  Ollama sinh câu trả lời. Chi phí đánh đổi chỉ là 1 lượt embed câu hỏi — vốn dĩ
  pipeline cũng phải làm, và rẻ hơn nhiều lần so với lượt sinh text.

LƯU TRỮ:
  Collection Qdrant riêng ``{COLLECTION_NAME}_semantic_cache``, dense-only, tái
  dùng ``QdrantClient`` sẵn có — không thêm dependency, có sẵn ANN search.

VÔ HIỆU HOÁ (phần dễ sai nhất):
  1. ``corpus_version`` — bộ đếm Redis, tăng mỗi khi Qdrant ghi/xoá vector thật
     (xem ``corpus_version.py``). Entry cache lưu version tại thời điểm tạo;
     khi tra cứu chỉ chấp nhận entry có version TRÙNG hiện tại. Sửa tài liệu
     xong là toàn bộ cache cũ mất hiệu lực ngay.
  2. TTL — lớp bảo vệ thứ 2, lọc theo ``created_at``.

KHÔNG CACHE:
  - Câu hỏi có ``history``: cùng một câu chữ nhưng ngữ cảnh hội thoại khác nhau
    thì nghĩa khác nhau, cache chung sẽ trả lời sai.
  - Câu trả lời bị guardrail chặn / độ tin cậy thấp: không nên đóng băng một
    câu trả lời tồi, vì tài liệu bổ sung sau đó có thể trả lời được.
"""

from __future__ import annotations

import logging
import time
import uuid
from typing import Any

from app.clients.qdrant_client import QdrantClient, QdrantPoint
from app.core.config import settings
from app.services.corpus_version import get_corpus_version

logger = logging.getLogger(__name__)


def cache_collection_name() -> str:
    return f"{settings.collection_name}_semantic_cache"


# ── Thống kê hit/miss (cho dashboard) ────────────────────────────────────────
# Counter Redis đơn giản, cùng kiểu best-effort với `corpus_version.py`: lazy
# import `job_store` bên trong hàm (module này KHÔNG import job_store ở
# top-level), lỗi Redis chỉ log warning chứ không được làm hỏng luồng RAG
# chính. `SemanticCacheService` bị khởi tạo mới mỗi request (xem
# `rag_service.py`) nên không thể đếm bằng attribute in-memory — phải đếm ở
# Redis, tách khỏi instance.
_HITS_KEY = "hoibantron:semcache:hits"
_MISSES_KEY = "hoibantron:semcache:misses"


def bump_semcache_hit() -> None:
    try:
        from app.core.job_store import job_store

        job_store.redis.incr(_HITS_KEY)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Không tăng được semcache hit counter: %s", exc)


def bump_semcache_miss() -> None:
    try:
        from app.core.job_store import job_store

        job_store.redis.incr(_MISSES_KEY)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Không tăng được semcache miss counter: %s", exc)


def get_stats() -> dict[str, Any]:
    """Số liệu hit-rate cho `GET /metrics/semantic-cache`. 0 nếu Redis lỗi/
    chưa có key (chưa lượt nào chạy qua)."""
    try:
        from app.core.job_store import job_store

        hits = int(job_store.redis.get(_HITS_KEY) or 0)
        misses = int(job_store.redis.get(_MISSES_KEY) or 0)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Không đọc được semcache stats (coi như 0): %s", exc)
        hits = misses = 0

    total = hits + misses
    return {
        "enabled": settings.semantic_cache_enabled,
        "threshold": settings.semantic_cache_threshold,
        "ttl_seconds": settings.semantic_cache_ttl_seconds,
        "hits": hits,
        "misses": misses,
        "hit_rate": round(hits / total, 4) if total else 0.0,
    }


class SemanticCacheService:
    """Tra cứu / lưu câu trả lời RAG theo độ tương đồng câu hỏi."""

    def __init__(self) -> None:
        self.enabled = settings.semantic_cache_enabled
        self.threshold = settings.semantic_cache_threshold
        self.ttl_seconds = settings.semantic_cache_ttl_seconds
        self._client: QdrantClient | None = None
        self._ensured = False

    def _get_client(self) -> QdrantClient:
        """Lấy client trỏ vào collection cache, tạo collection nếu chưa có.

        Tạo lười (lazy) để việc import module không chạm Qdrant — quan trọng cho
        unit test và cho lúc khởi động khi Qdrant chưa sẵn sàng.
        """
        if self._client is None:
            self._client = QdrantClient(collection=cache_collection_name())
        if not self._ensured:
            self._client.ensure_dense_collection()
            self._ensured = True
        return self._client

    def _freshness_filter(self, include_footer: bool) -> dict[str, Any]:
        """Chỉ nhận entry cùng corpus_version hiện tại, chưa hết TTL, và cùng
        chế độ ``include_footer``.

        ``include_footer`` phải nằm trong khoá cache vì nó đổi trực tiếp chuỗi
        ``answer`` (có/không có khối "📌 Trích dẫn"). Không tách thì caller kiểu
        "Flash" (không footer) và "Pro" (có footer) sẽ nhận nhầm bản của nhau.
        """
        return {
            "must": [
                {
                    "key": "corpus_version",
                    "match": {"value": get_corpus_version()},
                },
                {
                    "key": "include_footer",
                    "match": {"value": include_footer},
                },
                {
                    "key": "created_at",
                    "range": {"gte": time.time() - self.ttl_seconds},
                },
            ]
        }

    def lookup(
        self, embedding: list[float], include_footer: bool = True
    ) -> dict[str, Any] | None:
        """Trả về payload cache nếu có câu hỏi cũ đủ giống, ngược lại ``None``.

        Best-effort: mọi lỗi (Qdrant chưa sẵn sàng, collection chưa tồn tại...)
        đều được nuốt và coi như cache miss — cache hỏng không được làm hỏng
        luồng trả lời chính.
        """
        # Cache tắt hoặc không có embedding để tra: KHÔNG tính là 1 lượt tra
        # cứu thật (không bump hit/miss) — tránh hit-rate hiển thị sai lệch
        # khi cache đơn giản là đang tắt.
        if not self.enabled or not embedding:
            return None
        try:
            hits = self._get_client().search_dense(
                embedding,
                top_k=1,
                query_filter=self._freshness_filter(include_footer),
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Semantic cache lookup lỗi (coi như miss): %s", exc)
            bump_semcache_miss()
            return None

        if not hits:
            bump_semcache_miss()
            return None
        best = hits[0]
        score = best.get("score", 0.0)
        if score < self.threshold:
            bump_semcache_miss()
            return None

        payload = best.get("payload", {}) or {}
        logger.info(
            "Semantic cache HIT (cosine=%.4f >= %.2f) cho câu hỏi đã lưu: %r",
            score,
            self.threshold,
            str(payload.get("question", ""))[:80],
        )
        bump_semcache_hit()
        return {**payload, "cache_score": score}

    def store(
        self,
        question: str,
        embedding: list[float],
        answer: str,
        sources: list[dict[str, Any]],
        confidence: str,
        top_score: float,
        include_footer: bool = True,
    ) -> None:
        """Lưu 1 lượt hỏi-đáp vào cache. Best-effort, không raise ra ngoài."""
        if not self.enabled or not embedding or not answer:
            return
        try:
            point = QdrantPoint(
                id=str(uuid.uuid4()),
                vector=embedding,
                payload={
                    "question": question,
                    "answer": answer,
                    "sources": sources,
                    "confidence": confidence,
                    "top_score": top_score,
                    "include_footer": include_footer,
                    "created_at": time.time(),
                    "corpus_version": get_corpus_version(),
                },
            )
            self._get_client().upsert([point])
        except Exception as exc:  # noqa: BLE001
            logger.warning("Không lưu được semantic cache: %s", exc)

    def clear(self) -> None:
        """Xoá sạch cache (dùng cho endpoint quản trị / test thủ công)."""
        try:
            client = self._get_client()
            client._delete_by_filter({"must": []})
        except Exception as exc:  # noqa: BLE001
            logger.warning("Không xoá được semantic cache: %s", exc)
