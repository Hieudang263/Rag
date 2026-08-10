"""
Ollama Client
=============
HTTP client dùng chung để gọi Ollama API (generate, embeddings).
Sử dụng httpx (sync) với connection pooling.
Cung cấp sẵn logic Exponential Backoff Retry.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

# Dùng chung 1 httpx Client (sync) để tối ưu connection pool cho toàn bộ system
_http_client = httpx.Client(timeout=float(settings.ollama_generate_timeout))


class OllamaClient:
    """Utility class cung cấp các hàm gọi Ollama với Retry tích hợp."""

    @classmethod
    def call_with_retry(
        cls,
        endpoint: str,
        payload: dict[str, Any],
        max_retries: int = 5,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        """
        Gọi REST API của Ollama (vd: /api/generate, /api/embeddings).
        Có sẵn Exponential Backoff nếu gặp lỗi mạng hoặc 5xx.

        ``timeout``: ghi đè timeout cho riêng lượt gọi này (giây). ``None`` =
        dùng timeout mặc định của client dùng chung. Caller làm việc TUỲ CHỌN
        (vd tra semantic cache) nên truyền giá trị nhỏ để không kéo dài độ trễ
        của mọi request khi Ollama không phản hồi.

        Returns
        -------
        dict: JSON response từ Ollama.

        Raises
        ------
        RuntimeError: Nếu vượt quá số lần retry hoặc JSON lỗi.
        """
        url = f"{settings.ollama_url}{endpoint}"

        for attempt in range(max_retries + 1):
            try:
                if timeout is None:
                    resp = _http_client.post(url, json=payload)
                else:
                    resp = _http_client.post(url, json=payload, timeout=timeout)
                resp.raise_for_status()
                return resp.json()
            except httpx.HTTPError as exc:
                should_retry = False
                if isinstance(
                    exc, httpx.HTTPStatusError
                ) and exc.response.status_code in (429, 500, 502, 503, 504):
                    should_retry = True
                elif isinstance(
                    exc, httpx.ConnectError | httpx.ReadTimeout | httpx.WriteTimeout
                ):
                    should_retry = True

                if should_retry and attempt < max_retries:
                    delay = 2**attempt  # 1s, 2s, 4s...
                    logger.warning(
                        "Ollama API timeout/error (%s) at %s, retrying %d/%d in %ds...",
                        exc,
                        endpoint,
                        attempt + 1,
                        max_retries,
                        delay,
                    )
                    time.sleep(delay)
                else:
                    raise RuntimeError(
                        f"Ollama API call failed sau {max_retries} retries: {exc}"
                    ) from exc
            except json.JSONDecodeError as exc:
                raise RuntimeError(f"Ollama API trả về JSON lỗi: {exc}") from exc

        raise RuntimeError(f"Unknown error in call_with_retry for {endpoint}")

    @classmethod
    def stream_generate(cls, payload: dict[str, Any]) -> Any:
        """
        Gửi yêu cầu stream text từ Ollama /api/generate.
        Sử dụng httpx.stream để đọc luồng response theo từng dòng NDJSON.

        Yields
        ------
        dict: JSON parsed từ mỗi chunk trả về.
        """
        url = f"{settings.ollama_url}/api/generate"
        payload["stream"] = True

        try:
            with _http_client.stream("POST", url, json=payload) as response:
                response.raise_for_status()
                for line in response.iter_lines():
                    if line:
                        yield json.loads(line)
        except httpx.HTTPError as exc:
            raise RuntimeError(f"Lỗi mạng khi stream từ Ollama: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"Lỗi parse JSON stream từ Ollama: {exc}") from exc
