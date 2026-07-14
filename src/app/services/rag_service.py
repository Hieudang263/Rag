import asyncio
import logging
import time
from typing import Any

import httpx

from app.clients.qdrant_client import QdrantClient
from app.core.config import settings
from app.services.embedding_service import OllamaEmbedder

logger = logging.getLogger(__name__)


class RagService:
    def __init__(self):
        self.ollama_url = settings.ollama_url
        self.model_name = settings.model_name
        self.top_k = settings.top_k
        self.timeout = 60.0

    async def _search_chunks(self, question: str) -> list[dict[str, Any]]:
        """
        Giao tiếp với Vector DB (Qdrant) để lấy top-k chunks liên quan nhất.
        Thực hiện chạy trong threadpool vì embedding_service và qdrant_client
        hiện tại là synchronous.
        Giả định/để lại comment: Hàm này thay thế hoặc gọi đến logic search_chunks
        đã làm từ sprint trước, nhưng giữ lại full 'text' của chunk thay vì
        chỉ lấy excerpt.
        """

        def _sync_search() -> list[dict[str, Any]]:
            embedder = OllamaEmbedder()
            client = QdrantClient()
            vector = embedder.embed(question)
            hits = client.search(vector, self.top_k)

            chunks = []
            for hit in hits:
                payload = hit.get("payload") or {}
                chunks.append(
                    {
                        "chunk_id": str(hit.get("id", "")),
                        "source_file": payload.get("source_file", ""),
                        "text": payload.get("text", ""),
                        "score": hit.get("score", 0.0),
                    }
                )
            # Sắp xếp lại theo score giảm dần
            chunks.sort(key=lambda x: x["score"], reverse=True)
            return chunks

        return await asyncio.to_thread(_sync_search)

    async def ask(
        self, question: str
    ) -> tuple[str, list[dict[str, Any]], float, str, dict[str, int]]:
        """
        Xử lý logic RAG: Tìm kiếm chunks, ghép prompt và gọi Ollama.
        Trả về (answer, sources, latency_ms, model_name, token_usage).
        """
        start_time = time.perf_counter()

        # 1. Lấy top-k chunks
        chunks = await self._search_chunks(question)

        # Chuẩn bị sources cho response
        sources = [
            {
                "chunk_id": c["chunk_id"],
                "source_file": c["source_file"],
                "score": c["score"],
            }
            for c in chunks
        ]

        # 2. Ghép nối Prompt
        context_texts = []
        for i, c in enumerate(chunks, 1):
            context_texts.append(f"--- Nguồn {i} [{c['source_file']}] ---\n{c['text']}")

        context_str = "\n\n".join(context_texts)

        system_prompt = (
            "Bạn là một trợ lý ảo chuyên gia. Hãy trả lời câu hỏi của người dùng "
            "CHỈ DỰA VÀO các ngữ cảnh (context) được cung cấp bên dưới. "
            "Nếu ngữ cảnh không chứa thông tin để trả lời, "
            "hãy nói rõ là bạn không biết, "
            "tuyệt đối KHÔNG ĐƯỢC bịa đặt thông tin (no hallucination)."
        )

        prompt = (
            f"[System Prompt]\n{system_prompt}\n\n"
            f"[Context]\n{context_str}\n\n"
            f"[User Question]\n{question}"
        )

        # 3. Gọi Ollama API bằng httpx.AsyncClient với timeout 60s
        answer = ""
        token_usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}

        payload = {"model": self.model_name, "prompt": prompt, "stream": False}

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(
                    f"{self.ollama_url}/api/generate", json=payload
                )
                response.raise_for_status()
                data = response.json()

                answer = data.get("response", "")

                # Trích xuất token usage theo format của Ollama
                prompt_eval_count = data.get("prompt_eval_count", 0)
                eval_count = data.get("eval_count", 0)

                token_usage = {
                    "prompt_tokens": prompt_eval_count,
                    "completion_tokens": eval_count,
                    "total_tokens": prompt_eval_count + eval_count,
                }
        except Exception as e:
            logger.error(f"Error calling Ollama API: {e}")
            raise RuntimeError(f"Ollama generation failed: {e}") from e

        end_time = time.perf_counter()
        latency_ms = (end_time - start_time) * 1000.0

        return answer, sources, latency_ms, self.model_name, token_usage
