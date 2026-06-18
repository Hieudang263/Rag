from __future__ import annotations

import json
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
        if isinstance(model, dict) and model.get("name") == model_name:
            return True, "ok"
    return False, f"model '{model_name}' not found"


def get_readiness(config: Settings = settings) -> dict[str, object]:
    qdrant_ok, qdrant_message, _ = _check_http(f"{config.qdrant_url}/healthz")
    ollama_ok, ollama_message, ollama_payload = _check_http(
        f"{config.ollama_url}/api/tags"
    )
    model_ok, model_message = _ollama_model_available(ollama_payload, config.model_name)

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
