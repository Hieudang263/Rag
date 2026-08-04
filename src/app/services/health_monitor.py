"""Giám sát sức khỏe HẠ TẦNG (Qdrant/Ollama/Redis/Kafka) theo EDGE-TRIGGERED.

Vì sao không để browser tự poll: 1 tiến trình đã chết KHÔNG thể tự phát tín
hiệu "tôi chết" — nên bắt buộc phải có 1 chỗ chủ động dò. Ta gom về DUY NHẤT 1
vòng lặp phía server (chạy trong tiến trình ``api``), mỗi ``_INTERVAL`` giây dò
1 lần. CHỈ khi trạng thái ĐỔI mới publish snapshot vào kênh Redis
``pipeline_updates`` — kênh mà WebSocket ``/ws/pipeline-status`` forward sẵn ra
browser. Lúc mọi thứ ổn định → kênh im lặng, không traffic thừa.

Client mới lấy trạng thái hiện tại qua REST ``GET /health/services``
(``get_latest_snapshot``) vì WebSocket chỉ mang delta.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import socket
import time
from urllib.error import URLError
from urllib.request import urlopen

from app.core.config import settings
from app.core.job_store import job_store

logger = logging.getLogger(__name__)

CHANNEL = "pipeline_updates"
# Chu kỳ dò. Nhỏ = phát hiện sập nhanh hơn; vẫn chỉ publish khi ĐỔI trạng thái
# nên không sinh traffic lúc ổn định.
_INTERVAL = float(os.getenv("HEALTH_MONITOR_INTERVAL_SECONDS", "5"))

# Snapshot gần nhất — REST /health/services trả cái này cho client vừa mở trang.
_latest: dict | None = None


def _probe_http(url: str, timeout: float = 3.0) -> tuple[bool, str, float]:
    t0 = time.monotonic()
    try:
        with urlopen(url, timeout=timeout) as resp:
            resp.read()
            latency_ms = (time.monotonic() - t0) * 1000
            ok = 200 <= resp.status < 300
            return ok, "ok" if ok else f"status {resp.status}", latency_ms
    except URLError as exc:
        return False, str(exc.reason), (time.monotonic() - t0) * 1000
    except Exception as exc:  # noqa: BLE001 - mọi lỗi = coi như dịch vụ down
        return False, str(exc), (time.monotonic() - t0) * 1000


def _probe_redis() -> tuple[bool, str, float]:
    t0 = time.monotonic()
    try:
        job_store.redis.ping()
        return True, "ok", (time.monotonic() - t0) * 1000
    except Exception as exc:  # noqa: BLE001
        return False, str(exc), (time.monotonic() - t0) * 1000


def _probe_tcp(bootstrap: str) -> tuple[bool, str, float]:
    """Kafka không có endpoint HTTP — chỉ cần mở được TCP tới broker đầu tiên."""
    first = bootstrap.split(",")[0].strip()
    host, _, port = first.rpartition(":")
    t0 = time.monotonic()
    try:
        with socket.create_connection((host, int(port or 9092)), timeout=3):
            return True, "ok", (time.monotonic() - t0) * 1000
    except Exception as exc:  # noqa: BLE001
        return False, str(exc), (time.monotonic() - t0) * 1000


def probe_all() -> dict:
    """Dò 1 lượt cả 4 dịch vụ, trả snapshot chuẩn để publish/serve."""
    q_ok, q_msg, q_ms = _probe_http(f"{settings.qdrant_url}/healthz")
    o_ok, o_msg, o_ms = _probe_http(f"{settings.ollama_url}/api/tags")
    r_ok, r_msg, r_ms = _probe_redis()
    k_ok, k_msg, k_ms = _probe_tcp(settings.kafka_bootstrap_servers)

    services = [
        {"id": "qdrant", "name": "Qdrant DB", "icon": "🗄️",
         "ok": q_ok, "message": q_msg, "latency_ms": round(q_ms, 1)},
        {"id": "ollama", "name": "Ollama LLM", "icon": "🧠",
         "ok": o_ok, "message": o_msg, "latency_ms": round(o_ms, 1)},
        {"id": "redis", "name": "Redis", "icon": "⚡",
         "ok": r_ok, "message": r_msg, "latency_ms": round(r_ms, 1)},
        {"id": "kafka", "name": "Kafka", "icon": "🔀",
         "ok": k_ok, "message": k_msg, "latency_ms": round(k_ms, 1)},
    ]
    overall = "ok" if all(s["ok"] for s in services) else "degraded"
    return {
        "event_type": "health_status",
        "timestamp": time.time(),
        "overall": overall,
        "services": services,
    }


def get_latest_snapshot() -> dict:
    """Trạng thái hiện tại cho client mới (dò ngay nếu vòng lặp chưa chạy lần nào)."""
    global _latest
    if _latest is None:
        _latest = probe_all()
    return _latest


def _state_key(snapshot: dict) -> tuple:
    """Chỉ so (id, ok) — latency đổi mỗi vòng, KHÔNG coi là 'đổi trạng thái'."""
    return tuple((s["id"], s["ok"]) for s in snapshot["services"])


async def run_health_monitor() -> None:
    """Vòng lặp dò DUY NHẤT phía server; publish CHỈ khi (id, ok) khác lần trước."""
    global _latest
    prev_key: tuple | None = None
    logger.info("Health monitor started (interval=%.1fs)", _INTERVAL)
    while True:
        try:
            snapshot = await asyncio.to_thread(probe_all)
            _latest = snapshot
            key = _state_key(snapshot)
            if key != prev_key:
                prev_key = key
                await asyncio.to_thread(
                    job_store.redis.publish,
                    CHANNEL,
                    json.dumps(snapshot, ensure_ascii=False),
                )
                logger.info(
                    "Health changed → published (%s): %s",
                    snapshot["overall"],
                    {s["id"]: s["ok"] for s in snapshot["services"]},
                )
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.error("Health monitor loop error: %s", exc)
        await asyncio.sleep(_INTERVAL)
