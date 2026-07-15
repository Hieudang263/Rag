"""
Embedding Service
=================
Gọi Ollama /api/embeddings để sinh vector embedding từ văn bản.
"""

from __future__ import annotations

import json
import logging
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from tenacity import (
    before_sleep_log,
    retry,
    retry_if_exception,
    stop_after_attempt,
    wait_random_exponential,
)

from app.core.config import settings

logger = logging.getLogger(__name__)


def is_transient_error(exc: BaseException) -> bool:
    """Return True if the exception should be retried."""
    if isinstance(exc, HTTPError):
        # Only retry 5xx server errors, not 4xx client errors
        return exc.code >= 500
    if isinstance(exc, URLError | TimeoutError):
        # Retry connection issues or timeouts
        return True
    return False


class OllamaEmbedder:
    """Sinh vector embedding qua Ollama REST API."""

    def __init__(self) -> None:
        self.base_url = settings.ollama_url
        self.model = settings.ollama_embed_model

    @retry(
        retry=retry_if_exception(is_transient_error),
        wait=wait_random_exponential(multiplier=1, max=10),
        stop=stop_after_attempt(3),
        before_sleep=before_sleep_log(logger, logging.WARNING),
        reraise=True,
    )
    def _make_request(self, req: Request) -> bytes:
        with urlopen(req, timeout=60) as resp:
            return resp.read()

    def embed(self, text: str, is_query: bool = False) -> list[float]:
        """
        Gửi text đến Ollama và trả về vector embedding.

        Sử dụng Nomic Embed task prefixes:
        - Query: "search_query: "
        - Document: "search_document: "

        Raises
        ------
        RuntimeError nếu Ollama không trả về embedding hợp lệ.
        """
        prompt = text
        if "nomic" in self.model:
            prefix = "search_query: " if is_query else "search_document: "
            if not text.startswith("search_query:") and not text.startswith(
                "search_document:"
            ):
                prompt = f"{prefix}{text}"

        payload = json.dumps({"model": self.model, "prompt": prompt}).encode()
        req = Request(
            f"{self.base_url}/api/embeddings",
            data=payload,
            headers={"Content-Type": "application/json"},
        )
        try:
            resp_bytes = self._make_request(req)
            data = json.loads(resp_bytes.decode())
            embedding: list[float] = data["embedding"]
            return embedding
        except (URLError, KeyError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Ollama embedding failed: {exc}") from exc
