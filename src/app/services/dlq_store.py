"""Sổ theo dõi DLQ (Dead-Letter Queue) — để dashboard hiện được file 'chết hẳn'.

Lấy độ sâu DLQ trực tiếp từ Kafka topic ``document-file-dlq`` cần AdminClient +
đọc offset — nặng và bất đồng bộ khó gọi từ route sync. Thay vào đó, khi
``ingest-worker`` đẩy 1 message sang DLQ, ta ghi song song 1 bản ghi gọn vào
Redis (list ``metrics:dlq:recent`` + counter ``metrics:dlq:count``). Dashboard
đọc lại qua ``GET /metrics/dlq``. Đây là "chỉ số phái sinh" cho quan sát, KHÔNG
thay thế DLQ topic thật.

Quan hệ với ``app.services.dlq_replay``: module NÀY chỉ quan sát (ghi để dashboard
hiện), KHÔNG hành động — việc thử nạp lại (chỉ cho ``reason="qdrant_unavailable"``,
lịch 3'/6'/12', tối đa 3 lần) nằm ở ``dlq_replay``. 1 bản ghi ở đây có thể đại
diện cho NHIỀU lần rơi DLQ của CÙNG 1 file (mỗi lần replay thất bại lại ghi
thêm 1 dòng) — ``reason`` giúp phân biệt "đang còn cơ hội replay" với "đã dừng
hẳn" (khi ``dlq_replay`` hết lượt, nó tự log ERROR riêng, không đổi gì ở đây).
"""

from __future__ import annotations

import json
import logging
import time

from app.core.job_store import job_store

logger = logging.getLogger(__name__)

_RECENT_KEY = "metrics:dlq:recent"
_COUNT_KEY = "metrics:dlq:count"
_MAX_RECENT = 50  # chỉ giữ 50 bản ghi gần nhất cho UI, đủ để soi nhanh


def _s(v: object) -> str:
    return v.decode() if isinstance(v, bytes) else str(v)


def record(source_path: str, error: str, reason: str = "unknown") -> None:
    """Ghi 1 lần file rơi DLQ. Best-effort — lỗi Redis không được chặn worker.

    ``reason`` khớp nhãn từ ``ingest_worker._classify_dlq_reason`` (vd
    "qdrant_unavailable"/"qdrant_rejected"/"file_corrupt"/"other_infra_error")
    — field optional nên dashboard cũ (chưa đọc field này) không vỡ."""
    r = job_store.redis
    item = {
        "source": source_path,
        "error": (error or "")[:500],  # cắt để không phình Redis vì traceback dài
        "reason": reason,
        "ts": time.time(),
    }
    try:
        pipe = r.pipeline()
        pipe.lpush(_RECENT_KEY, json.dumps(item, ensure_ascii=False))
        pipe.ltrim(_RECENT_KEY, 0, _MAX_RECENT - 1)
        pipe.incr(_COUNT_KEY)
        pipe.execute()
    except Exception as exc:  # noqa: BLE001
        logger.debug("dlq_store.record lỗi: %s", exc)


def get_snapshot(limit: int = _MAX_RECENT) -> dict:
    """Tổng số file từng rơi DLQ + danh sách gần nhất (cho /metrics/dlq)."""
    r = job_store.redis
    try:
        total = int(_s(r.get(_COUNT_KEY) or 0))
    except Exception:  # noqa: BLE001
        total = 0
    items: list[dict] = []
    try:
        for raw in r.lrange(_RECENT_KEY, 0, max(0, limit - 1)):
            try:
                items.append(json.loads(_s(raw)))
            except Exception:  # noqa: BLE001
                continue
    except Exception as exc:  # noqa: BLE001
        logger.debug("dlq_store.get_snapshot lỗi: %s", exc)
    return {"total": total, "recent": items}
