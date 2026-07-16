"""
Embedding Service
=================
Gọi Ollama /api/embeddings để sinh vector embedding từ văn bản.
Sử dụng chung OllamaClient với connection pool (httpx).
"""

from __future__ import annotations

import logging

from app.core.config import settings
from app.core.ollama_client import OllamaClient

logger = logging.getLogger(__name__)


class OllamaEmbedder:
    """Sinh vector embedding qua Ollama REST API (Sử dụng httpx)."""

    def __init__(self) -> None:
        self.model = settings.model_name

    def embed(self, text: str) -> list[float]:
        """
        Gửi text đến Ollama và trả về vector embedding.

        Raises
        ------
        RuntimeError nếu Ollama không trả về embedding hợp lệ sau khi retry.
        """
        payload = {"model": self.model, "prompt": text}
        try:
            data = OllamaClient.call_with_retry("/api/embeddings", payload)
            embedding: list[float] = data["embedding"]
            return embedding
        except (KeyError, RuntimeError) as exc:
            raise RuntimeError(f"Ollama embedding failed: {exc}") from exc
