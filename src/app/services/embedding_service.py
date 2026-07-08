"""
Embedding Service
=================
Gọi Ollama /api/embeddings để sinh vector embedding từ văn bản.
"""

from __future__ import annotations

import json
from urllib.error import URLError
from urllib.request import Request, urlopen

from app.core.config import settings


class OllamaEmbedder:
    """Sinh vector embedding qua Ollama REST API."""

    def __init__(self) -> None:
        self.base_url = settings.ollama_url
        self.model = settings.model_name

    def embed(self, text: str) -> list[float]:
        """
        Gửi text đến Ollama và trả về vector embedding.

        Raises
        ------
        RuntimeError nếu Ollama không trả về embedding hợp lệ.
        """
        payload = json.dumps({"model": self.model, "prompt": text}).encode()
        req = Request(
            f"{self.base_url}/api/embeddings",
            data=payload,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urlopen(req, timeout=60) as resp:
                data = json.loads(resp.read().decode())
            embedding: list[float] = data["embedding"]
            return embedding
        except (URLError, KeyError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Ollama embedding failed: {exc}") from exc
