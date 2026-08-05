"""
Corpus Version Counter
=======================
Bộ đếm nguyên tăng dần lưu trong Redis, dùng để vô hiệu hoá Semantic Response
Cache khi corpus thay đổi. ``qdrant_client`` gọi ``bump_corpus_version()`` ngay
sau khi ghi/xoá vector THÀNH CÔNG; ``semantic_cache_service`` gọi
``get_corpus_version()`` khi tra cứu/ghi cache và loại bỏ entry có version khác
hiện tại — tránh trả lời cũ sau khi tài liệu đã bị sửa/xoá.

Tách thành module nhỏ, không phụ thuộc lẫn nhau giữa 2 phía (ghi ở
``qdrant_client``, đọc ở ``semantic_cache_service``), thay vì import chéo.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

REDIS_KEY = "hoibantron:corpus_version"


def bump_corpus_version() -> None:
    """Gọi sau khi ingest hoặc xoá tài liệu THÀNH CÔNG (đã đổi nội dung Qdrant
    thật sự — không gọi khi chỉ đổi metadata như promote alias).

    Best-effort: lỗi Redis không được làm hỏng luồng ingest/xoá chính — hậu quả
    tệ nhất khi bump thất bại là cache có thể phục vụ 1 câu trả lời cũ cho tới
    khi TTL hết hạn, không phải mất dữ liệu.
    """
    try:
        from app.core.job_store import job_store

        job_store.redis.incr(REDIS_KEY)
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Không tăng được corpus_version (cache có thể phục vụ dữ liệu cũ): %s",
            exc,
        )


def get_corpus_version() -> int:
    """Trả về corpus_version hiện tại; ``0`` nếu Redis lỗi hoặc key chưa tồn tại.

    An toàn ở dạng "fail closed cho cache": nếu Redis lỗi, coi như version 0 ở
    cả 2 phía đọc/ghi (nhất quán với nhau), không làm sai kết quả tra cứu.
    """
    try:
        from app.core.job_store import job_store

        value = job_store.redis.get(REDIS_KEY)
        return int(value) if value is not None else 0
    except Exception as exc:  # noqa: BLE001
        logger.warning("Không đọc được corpus_version (coi như 0): %s", exc)
        return 0
