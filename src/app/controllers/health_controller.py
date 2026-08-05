from __future__ import annotations

from app.core.config import Settings, settings
from app.core.config_redact import redact_settings
from app.services.health_checks import (
    check_qdrant_ready,
    ollama_model_available,
    probe_http,
)


def get_liveness() -> dict[str, str]:
    return {"status": "ok"}


def get_detailed_health(config: Settings = settings) -> dict[str, object]:
    """Diagnostic endpoint: kiểm tra kết nối + đo latency Qdrant và Ollama."""
    qdrant_ok, qdrant_msg, qdrant_ms, _ = probe_http(f"{config.qdrant_url}/healthz")
    ollama_ok, ollama_msg, ollama_ms, _ = probe_http(config.ollama_url)

    overall = "ok" if qdrant_ok and ollama_ok else "degraded"
    return {
        "status": overall,
        "checks": {
            "qdrant": {
                "ok": qdrant_ok,
                "latency_ms": round(qdrant_ms, 2),
                "message": qdrant_msg,
            },
            "ollama": {
                "ok": ollama_ok,
                "latency_ms": round(ollama_ms, 2),
                "message": ollama_msg,
            },
        },
    }


def get_readiness(config: Settings = settings) -> dict[str, object]:
    # "Reachable + collection exists" (không chỉ server sống) — đúng yêu cầu
    # đề bài, tránh báo "ready" giả lúc chưa ingest lần nào.
    qdrant_ok, qdrant_message, _ = check_qdrant_ready(
        config.qdrant_url, config.collection_name
    )
    ollama_ok, ollama_message, _, ollama_payload = probe_http(
        f"{config.ollama_url}/api/tags"
    )
    llm_ok, llm_message = ollama_model_available(
        ollama_payload, config.ollama_llm_model
    )
    embed_ok, embed_message = ollama_model_available(
        ollama_payload, config.ollama_embed_model
    )

    model_ok = llm_ok and embed_ok
    model_message = f"LLM: {llm_message} | Embed: {embed_message}"

    ready = qdrant_ok and ollama_ok and model_ok
    return {
        "status": "ok" if ready else "degraded",
        "checks": {
            "qdrant": {"ok": qdrant_ok, "message": qdrant_message},
            "ollama": {"ok": ollama_ok, "message": ollama_message},
            "model": {"ok": model_ok, "message": model_message},
        },
        # Che secret trước khi trả ra — endpoint này KHÔNG yêu cầu đăng nhập.
        "config": redact_settings(config),
    }
