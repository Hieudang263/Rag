from __future__ import annotations

import json
import time
from dataclasses import asdict
from urllib.error import URLError
from urllib.request import urlopen

from app.core.config import Settings, settings


def get_liveness() -> dict[str, str]:
    return {"status": "ok"}


def _check_http(url: str) -> tuple[bool, str, object | None]:
    try:
        with urlopen(url, timeout=3) as response:
            body = response.read().decode("utf-8")
            if 200 <= response.status < 300:
                return True, "ok", body
            return False, f"unexpected status {response.status}", body
    except URLError as exc:
        return False, str(exc.reason), None
    except Exception as exc:  # pragma: no cover - defensive fallback
        return False, str(exc), None


def _ollama_model_available(payload: object, model_name: str) -> tuple[bool, str]:
    if not isinstance(payload, str) or not payload:
        return False, "empty model list"

    try:
        data = json.loads(payload)
    except json.JSONDecodeError:
        return False, "invalid model list response"

    models = data.get("models", []) if isinstance(data, dict) else []
    for model in models:
        if not isinstance(model, dict):
            continue
        full_name: str = model.get("name", "")
        # khớp cả "llama3.2" lẫn "llama3.2:latest"
        if full_name == model_name or full_name.startswith(f"{model_name}:"):
            return True, "ok"
    return False, f"model '{model_name}' not found"


def _check_http_latency(url: str) -> tuple[bool, str, float]:
    """Probe url, trả về (ok, message, latency_ms)."""
    t0 = time.monotonic()
    try:
        with urlopen(url, timeout=5) as response:
            response.read()
            latency_ms = (time.monotonic() - t0) * 1000
            ok = 200 <= response.status < 300
            return ok, "ok" if ok else f"status {response.status}", latency_ms
    except URLError as exc:
        latency_ms = (time.monotonic() - t0) * 1000
        return False, str(exc.reason), latency_ms
    except Exception as exc:  # pragma: no cover
        latency_ms = (time.monotonic() - t0) * 1000
        return False, str(exc), latency_ms


def get_detailed_health(config: Settings = settings) -> dict[str, object]:
    """Diagnostic endpoint: kiểm tra kết nối + đo latency Qdrant và Ollama."""
    qdrant_ok, qdrant_msg, qdrant_ms = _check_http_latency(
        f"{config.qdrant_url}/healthz"
    )
    ollama_ok, ollama_msg, ollama_ms = _check_http_latency(config.ollama_url)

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
    qdrant_ok, qdrant_message, _ = _check_http(f"{config.qdrant_url}/healthz")
    ollama_ok, ollama_message, ollama_payload = _check_http(
        f"{config.ollama_url}/api/tags"
    )
    llm_ok, llm_message = _ollama_model_available(
        ollama_payload, config.ollama_llm_model
    )
    embed_ok, embed_message = _ollama_model_available(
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
        "config": asdict(config),
    }
