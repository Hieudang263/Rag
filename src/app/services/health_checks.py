"""Logic probe hạ tầng dùng CHUNG cho `health_controller.py` (endpoint
one-shot `/health/detailed`, `/ready`) và `health_monitor.py` (vòng lặp probe
5s/lần nuôi dashboard). Trước đây mỗi bên tự viết 1 bản gần giống hệt nhau —
gộp về đây để sửa 1 chỗ, không lệch pha giữa "Swagger nói ok" và "dashboard
nói lỗi" (hoặc ngược lại) vì 2 bản trôi dạt theo thời gian.
"""

from __future__ import annotations

import json
import time
from urllib.error import URLError
from urllib.request import urlopen


def probe_http(url: str, timeout: float = 5.0) -> tuple[bool, str, float, str | None]:
    """GET 1 url, đo latency, trả kèm body (dùng để soi model list Ollama).

    Trả `(ok, message, latency_ms, body)` — `body=None` khi lỗi mạng/timeout.
    """
    t0 = time.monotonic()
    try:
        with urlopen(url, timeout=timeout) as response:
            body = response.read().decode("utf-8")
            latency_ms = (time.monotonic() - t0) * 1000
            ok = 200 <= response.status < 300
            message = "ok" if ok else f"unexpected status {response.status}"
            return ok, message, latency_ms, body
    except URLError as exc:
        return False, str(exc.reason), (time.monotonic() - t0) * 1000, None
    except Exception as exc:  # noqa: BLE001 - mọi lỗi khác = coi như dịch vụ down
        return False, str(exc), (time.monotonic() - t0) * 1000, None


def ollama_model_available(payload: object, model_name: str) -> tuple[bool, str]:
    """Soi 1 model có trong danh sách trả về từ `GET /api/tags` không.

    `payload` là body thô (chuỗi JSON) lấy từ `probe_http()` ở trên.
    """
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


def check_qdrant_ready(
    qdrant_url: str, collection_name: str, timeout: float = 5.0
) -> tuple[bool, str, float]:
    """Readiness thật sự của Qdrant: KHÔNG chỉ "server có chạy" (`/healthz`)
    mà còn "collection đã tồn tại chưa" — đúng yêu cầu đề bài ("Qdrant
    reachable + collection exists"). Lần đầu setup (chưa ingest lần nào) sẽ
    thấy readiness báo lỗi rõ ràng thay vì báo "ok" giả khi query/search sẽ
    404 ngay sau đó.

    Dùng cùng path REST mà `QdrantClient.ensure_collection()` dùng để tạo
    collection (`GET /collections/{name}`), tránh thêm dependency riêng.
    """
    t0 = time.monotonic()
    try:
        with urlopen(
            f"{qdrant_url}/collections/{collection_name}", timeout=timeout
        ) as response:
            latency_ms = (time.monotonic() - t0) * 1000
            if 200 <= response.status < 300:
                return True, "ok", latency_ms
            return False, f"unexpected status {response.status}", latency_ms
    except URLError as exc:
        latency_ms = (time.monotonic() - t0) * 1000
        # HTTPError (con của URLError) mang theo .code — 404 nghĩa là Qdrant
        # sống nhưng collection chưa được tạo (chưa ingest lần nào).
        code = getattr(exc, "code", None)
        if code == 404:
            return (
                False,
                f"collection '{collection_name}' chưa tồn tại "
                "— chạy /ingest/run để tạo",
                latency_ms,
            )
        return False, str(getattr(exc, "reason", exc)), latency_ms
    except Exception as exc:  # noqa: BLE001
        return False, str(exc), (time.monotonic() - t0) * 1000
