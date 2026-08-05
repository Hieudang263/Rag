"""Sổ trạng thái CONNECTOR (nguồn nạp) — dùng chung giữa các container qua Redis.

Bối cảnh: ``scheduler`` (container riêng) chạy các vòng poll GDrive/S3/Email/
Telegram; ``file_watcher`` (container riêng) canh Local Inbox. Nhưng bảng
"Connector Health" lại nằm ở dashboard do ``api`` phục vụ. 3 tiến trình khác
process → không share được biến RAM → phải qua Redis.

Cơ chế EDGE-TRIGGERED: ``report()`` ghi trạng thái mới nhất vào Redis hash
``connector:status:{id}``; CHỈ khi cờ ``ok`` ĐỔI (up↔down) mới ``publish`` cả
snapshot vào kênh ``pipeline_updates`` — kênh mà WebSocket ``/ws/pipeline-status``
đã forward sẵn ra browser. Lúc mọi thứ ổn định → không có traffic thừa.

Client mới mở trang lấy trạng thái hiện tại qua REST ``GET /health/connectors``
(gọi ``get_snapshot``), vì WebSocket chỉ mang delta.
"""

from __future__ import annotations

import json
import logging
import time

from app.core.job_store import job_store

logger = logging.getLogger(__name__)

CHANNEL = "pipeline_updates"
_KEY_PREFIX = "connector:status:"
_IDS_KEY = "connector:ids"
# Giữ trạng thái 24h — email IMAP IDLE có thể "im" tới ~29 phút giữa 2 lần báo
# (block chờ mail), nên TTL phải rộng, KHÔNG dùng làm thước đo "còn sống".
_TTL = 86400

# Tên đẹp + icon cho UI. Khớp id với hằng SOURCES ở frontend (page.tsx) để bảng
# Connector Health và các hàng log Tab Ingestion nhất quán màu/nhãn.
META: dict[str, dict[str, str]] = {
    "inbox": {"name": "Local Inbox", "icon": "📁"},
    "gdrive": {"name": "Google Drive", "icon": "☁️"},
    "s3": {"name": "S3 Bucket", "icon": "🪣"},
    "email": {"name": "Email IMAP", "icon": "✉️"},
    "telegram": {"name": "Telegram Bot", "icon": "✈️"},
}
# Thứ tự hiển thị cố định (không phụ thuộc thứ tự set trả về).
ORDER = ["inbox", "gdrive", "s3", "email", "telegram"]


def _s(v: object) -> str:
    """Giải mã giá trị Redis (bytes khi decode_responses=False, như job_store)."""
    return v.decode() if isinstance(v, bytes) else str(v)


def report(
    connector_id: str,
    ok: bool,
    message: str = "",
    enabled: bool = True,
) -> None:
    """Ghi trạng thái 1 connector; publish snapshot NẾU cờ ok đổi (edge-triggered)."""
    r = job_store.redis
    key = f"{_KEY_PREFIX}{connector_id}"
    try:
        prev_raw = r.hget(key, "ok")
    except Exception as exc:  # noqa: BLE001 - Redis tạm chết: bỏ qua, không chặn loop
        logger.debug("connector_status.report đọc prev lỗi: %s", exc)
        prev_raw = None
    prev_ok = None if prev_raw is None else (_s(prev_raw) == "1")

    mapping = {
        "ok": "1" if ok else "0",
        "message": message or "",
        "enabled": "1" if enabled else "0",
        "ts": repr(time.time()),
    }
    try:
        r.hset(key, mapping=mapping)
        r.expire(key, _TTL)
        r.sadd(_IDS_KEY, connector_id)
    except Exception as exc:  # noqa: BLE001
        logger.debug("connector_status.report ghi lỗi: %s", exc)
        return

    if prev_ok is None or prev_ok != ok:
        try:
            r.publish(CHANNEL, json.dumps(get_snapshot(), ensure_ascii=False))
        except Exception as exc:  # noqa: BLE001
            logger.error("connector_status publish lỗi: %s", exc)


def get_snapshot() -> dict:
    """Snapshot TẤT CẢ connector đã biết (kể cả chưa report → 'unknown').

    Luôn trả đủ ``ORDER`` để bảng UI có hàng cố định, không nhấp nháy khi 1
    connector chưa kịp báo cáo lần đầu."""
    r = job_store.redis
    connectors = []

    # 1 round-trip cho CẢ 5 connector thay vì 5 lệnh hgetall tuần tự — quan
    # trọng lúc Redis chết: mỗi lệnh chờ đủ socket_timeout (3s) mới bỏ cuộc,
    # 5 lệnh tuần tự = tối đa 15s treo. Pipeline gộp lại chỉ chịu timeout 1 lần.
    try:
        pipe = r.pipeline()
        for cid in ORDER:
            pipe.hgetall(f"{_KEY_PREFIX}{cid}")
        results = pipe.execute()
    except Exception as exc:  # noqa: BLE001 - Redis chết: coi như mọi connector rỗng
        logger.debug("connector_status.get_snapshot pipeline lỗi: %s", exc)
        results = [None] * len(ORDER)

    for cid, h in zip(ORDER, results):
        meta = META.get(cid, {"name": cid, "icon": "🔌"})
        if h:
            d = {_s(k): _s(v) for k, v in h.items()}
            connectors.append(
                {
                    "id": cid,
                    "name": meta["name"],
                    "icon": meta["icon"],
                    "enabled": d.get("enabled") == "1",
                    "ok": d.get("ok") == "1",
                    "message": d.get("message", ""),
                    "ts": float(d.get("ts") or 0),
                }
            )
        else:
            # Chưa có báo cáo nào — connector chưa khởi động / đã tắt hẳn.
            connectors.append(
                {
                    "id": cid,
                    "name": meta["name"],
                    "icon": meta["icon"],
                    "enabled": False,
                    "ok": False,
                    "message": "chưa có dữ liệu",
                    "ts": 0.0,
                }
            )

    overall_enabled = [c for c in connectors if c["enabled"]]
    healthy = all(c["ok"] for c in overall_enabled) if overall_enabled else True
    return {
        "event_type": "connector_status",
        "timestamp": time.time(),
        "overall": "ok" if healthy else "degraded",
        "connectors": connectors,
    }
