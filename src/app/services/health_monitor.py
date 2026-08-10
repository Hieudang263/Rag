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

from app.core.config import settings
from app.core.job_store import job_store
from app.services.corpus_version import get_corpus_version
from app.services.health_checks import ollama_model_available, probe_http

logger = logging.getLogger(__name__)

CHANNEL = "pipeline_updates"
# Chu kỳ dò. Nhỏ = phát hiện sập nhanh hơn; vẫn chỉ publish khi ĐỔI trạng thái
# nên không sinh traffic lúc ổn định.
_INTERVAL = float(os.getenv("HEALTH_MONITOR_INTERVAL_SECONDS", "5"))

# Snapshot gần nhất — REST /health/services trả cái này cho client vừa mở trang.
_latest: dict | None = None


def _probe_http(url: str, timeout: float = 3.0) -> tuple[bool, str, float]:
    ok, message, latency_ms, _body = probe_http(url, timeout=timeout)
    return ok, message, latency_ms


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
    """Dò 1 lượt cả 5 check (Qdrant/Ollama/Redis/Kafka + model), trả snapshot
    chuẩn để publish/serve."""
    q_ok, q_msg, q_ms = _probe_http(f"{settings.qdrant_url}/healthz")
    # Cần body (danh sách model) để soi model, không chỉ latency — dùng thẳng
    # probe_http() thay vì wrapper _probe_http() ở trên.
    o_ok, o_msg, o_ms, o_body = probe_http(f"{settings.ollama_url}/api/tags")
    r_ok, r_msg, r_ms = _probe_redis()
    k_ok, k_msg, k_ms = _probe_tcp(settings.kafka_bootstrap_servers)

    # Check "model" (LLM + Embed có sẵn trong Ollama chưa) — trước đây CHỈ có
    # ở `/ready` (một lần, lúc client tự gọi), không nằm trong vòng probe liên
    # tục này nên chưa từng lộ ra dashboard/WS. Soi luôn từ body đã có sẵn của
    # check "ollama" phía trên — không tốn thêm 1 lượt gọi mạng.
    llm_ok, llm_msg = ollama_model_available(o_body, settings.ollama_llm_model)
    embed_ok, embed_msg = ollama_model_available(o_body, settings.ollama_embed_model)
    model_ok = o_ok and llm_ok and embed_ok
    # LUÔN giữ định dạng "LLM: .. | Embed: .." (kể cả lúc ok) — khớp đúng
    # `/ready` (health_controller.py) để UI parse tách 2 badge LLM/Embed được
    # bằng 1 logic duy nhất, không cần biết snapshot tới từ đâu.
    model_msg = f"LLM: {llm_msg} | Embed: {embed_msg}"

    services = [
        {
            "id": "qdrant",
            "name": "Qdrant DB",
            "icon": "🗄️",
            "ok": q_ok,
            "message": q_msg,
            "latency_ms": round(q_ms, 1),
        },
        {
            "id": "ollama",
            "name": "Ollama LLM",
            "icon": "🧠",
            "ok": o_ok,
            "message": o_msg,
            "latency_ms": round(o_ms, 1),
        },
        {
            "id": "model",
            "name": "LLM Models",
            "icon": "🧩",
            "ok": model_ok,
            "message": model_msg,
            "latency_ms": round(o_ms, 1),
        },
        {
            "id": "redis",
            "name": "Redis",
            "icon": "⚡",
            "ok": r_ok,
            "message": r_msg,
            "latency_ms": round(r_ms, 1),
        },
        {
            "id": "kafka",
            "name": "Kafka",
            "icon": "🔀",
            "ok": k_ok,
            "message": k_msg,
            "latency_ms": round(k_ms, 1),
        },
    ]
    overall = "ok" if all(s["ok"] for s in services) else "degraded"
    return {
        "event_type": "health_status",
        "timestamp": time.time(),
        "overall": overall,
        "services": services,
        # Bộ đếm corpus (tăng mỗi lần Qdrant ghi/xoá vector) — rẻ (1 lệnh Redis
        # GET), đi kèm sẵn snapshot hạ tầng để UI hiện luôn, không cần endpoint
        # riêng.
        "corpus_version": get_corpus_version(),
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
