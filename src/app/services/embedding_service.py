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
        self.model = settings.ollama_embed_model

    def embed(self, text: str, is_query: bool = False) -> list[float]:
        """
        Gửi text đến Ollama và trả về vector embedding.

        Sử dụng Nomic Embed task prefixes:
        - Query: "search_query: "
        - Document: "search_document: "

        Raises
        ------
        RuntimeError nếu Ollama không trả về embedding hợp lệ sau khi retry.
        """
        prompt = text
        if "nomic" in self.model:
            prefix = "search_query: " if is_query else "search_document: "
            if not text.startswith("search_query:") and not text.startswith(
                "search_document:"
            ):
                prompt = f"{prefix}{text}"

        payload = {"model": self.model, "prompt": prompt}
        try:
            data = OllamaClient.call_with_retry("/api/embeddings", payload)
            embedding: list[float] = data["embedding"]
            return embedding
        except (KeyError, RuntimeError) as exc:
            raise RuntimeError(f"Ollama embedding failed: {exc}") from exc

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        """
        Nhúng vector một loạt văn bản sử dụng endpoint /api/embed (Batch API).
        Cải thiện cực lớn hiệu năng Data Pipeline vì loại bỏ được overhead
        HTTP của vòng lặp.

        Raises
        ------
        RuntimeError nếu Ollama không trả về embeddings hợp lệ sau khi retry.
        """
        payload = {"model": self.model, "input": texts}
        try:
            data = OllamaClient.call_with_retry("/api/embed", payload)
            embeddings: list[list[float]] = data.get("embeddings", [])
            if not embeddings or len(embeddings) != len(texts):
                raise RuntimeError(
                    "Batch embedding returned mismatched count: "
                    f"{len(embeddings)} != {len(texts)}"
                )
            return embeddings
        except (KeyError, RuntimeError) as exc:
            raise RuntimeError(f"Ollama batch embedding failed: {exc}") from exc
