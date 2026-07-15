import asyncio
import logging
import time
from typing import Any

from app.clients.qdrant_client import QdrantClient
from app.core.config import settings
from app.core.http_client import HttpClientManager
from app.services.embedding_service import OllamaEmbedder

logger = logging.getLogger(__name__)


class RagService:
    def __init__(self):
        self.ollama_url = settings.ollama_url
        self.model_name = settings.ollama_llm_model
        self.top_k = settings.top_k
        self.timeout = 60.0

        self.system_prompt = (
            "Bạn là một trợ lý ảo chuyên gia. Hãy trả lời câu hỏi của người dùng "
            "CHỈ DỰA VÀO các ngữ cảnh (context) được cung cấp bên dưới. "
            "Nếu ngữ cảnh không chứa thông tin để trả lời, "
            "hãy nói rõ là bạn không biết, "
            "tuyệt đối KHÔNG ĐƯỢC bịa đặt thông tin (no hallucination)."
        )

    async def _search_chunks(self, question: str) -> list[dict[str, Any]]:
        """
        Giao tiếp với Vector DB (Qdrant) để lấy top-k chunks liên quan nhất.
        Thực hiện chạy trong threadpool vì embedding_service và qdrant_client
        hiện tại là synchronous.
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

    def _estimate_token_count(self, text: str) -> int:
        """
        Ước lượng số lượng token cho một đoạn văn bản.
        Sử dụng công thức tính nhanh: trung bình mỗi token tương đương
        4 ký tự (char_count / 4).
        """
        if not text:
            return 0
        return len(text) // 4

    def truncate_context(
        self, chunks: list[dict[str, Any]], question: str, max_tokens: int = 3000
    ) -> tuple[list[dict[str, Any]], int]:
        """
        Duyệt qua danh sách chunk theo thứ tự (đã được sắp xếp độ liên quan giảm dần).
        Nếu thêm một chunk làm tổng số token vượt quá `max_tokens`, hệ thống sẽ cắt bỏ
        chunk đó và các chunk tiếp theo ở cuối danh sách.
        Trả về danh sách các chunk đã được giữ lại và tổng token ước tính.
        """
        # Ước tính trước số lượng token của System Prompt và User Question
        base_prompt = (
            f"[System Prompt]\n{self.system_prompt}\n\n"
            f"[Context]\n\n\n"
            f"[User Question]\n{question}"
        )
        current_tokens = self._estimate_token_count(base_prompt)

        truncated_chunks = []
        for i, chunk in enumerate(chunks, 1):
            chunk_text = f"--- Nguồn {i} [{chunk['source_file']}] ---\n{chunk['text']}"
            # Cộng thêm token của kí tự nối '\n\n' nếu có nhiều hơn 1 chunk
            delimiter_tokens = (
                self._estimate_token_count("\n\n") if truncated_chunks else 0
            )
            chunk_tokens = self._estimate_token_count(chunk_text) + delimiter_tokens

            if current_tokens + chunk_tokens > max_tokens:
                logger.info(
                    "Context window limit reached. "
                    f"Truncating {len(chunks) - len(truncated_chunks)} chunks."
                )
                break

            truncated_chunks.append(chunk)
            current_tokens += chunk_tokens

        return truncated_chunks, current_tokens

    def build_prompt(self, chunks: list[dict[str, Any]], question: str) -> str:
        """
        Ghép System prompt + Context sau khi đã cắt tỉa + Question
        một cách có cấu trúc rõ ràng.
        """
        context_texts = []
        for i, c in enumerate(chunks, 1):
            context_texts.append(f"--- Nguồn {i} [{c['source_file']}] ---\n{c['text']}")

        context_str = "\n\n".join(context_texts)

        prompt = (
            f"[System Prompt]\n{self.system_prompt}\n\n"
            f"[Context]\n{context_str}\n\n"
            f"[User Question]\n{question}"
        )
        return prompt

    async def ask(
        self, question: str
    ) -> tuple[str, list[dict[str, Any]], float, str, dict[str, int], str, float]:
        """
        Xử lý logic RAG: Tìm kiếm chunks, cắt bớt context chống tràn,
        ghép prompt và gọi Ollama.
        Trả về (answer, sources, latency_ms, model_name, token_usage,
        confidence, top_score).
        """
        guardrail_start_time = time.perf_counter()

        # 1. Lấy top-k chunks
        chunks = await self._search_chunks(question)

        # 2. Guardrail Logic: Chặn nếu điểm số thấp
        top_score = chunks[0]["score"] if chunks else 0.0
        if top_score < settings.rag_min_score:
            logger.info(
                f"Guardrail triggered: top_score={top_score} < {settings.rag_min_score}"
            )
            latency_ms = (time.perf_counter() - guardrail_start_time) * 1000.0
            return (
                "Không tìm thấy thông tin đủ tin cậy trong tài liệu "
                "để trả lời câu hỏi của bạn.",
                [],
                latency_ms,
                self.model_name,
                {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                "low",
                top_score,
            )

        # 3. Xử lý giới hạn Context (Truncation Logic) giới hạn ở 3000 tokens
        truncated_chunks, estimated_tokens = self.truncate_context(
            chunks, question, max_tokens=3000
        )

        # Chuẩn bị sources cho response từ các chunk đã được giữ lại
        sources = [
            {
                "chunk_id": c["chunk_id"],
                "source_file": c["source_file"],
                "score": c["score"],
            }
            for c in truncated_chunks
        ]

        # 3. Ghép nối Prompt hoàn chỉnh
        prompt = self.build_prompt(truncated_chunks, question)

        # 4. Gọi Ollama API & Đo Latency
        answer = ""
        token_usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        payload = {"model": self.model_name, "prompt": prompt, "stream": False}

        try:
            client = HttpClientManager.get_client()

            # Đo thời gian thực tế từ trước khi gửi request đến Ollama
            # cho đến khi nhận response hoàn chỉnh
            api_start_time = time.perf_counter()

            response = await client.post(
                f"{self.ollama_url}/api/generate", json=payload, timeout=self.timeout
            )
            response.raise_for_status()

            api_end_time = time.perf_counter()

            data = response.json()

            # Parse Response từ Ollama
            answer = data.get("response", "")

            # Trích xuất chính xác token tiêu thụ từ payload response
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

        # Tính toán latency_ms từ perf_counter
        latency_ms = (api_end_time - api_start_time) * 1000.0
        confidence = "high" if top_score >= 0.8 else "medium"

        return (
            answer,
            sources,
            latency_ms,
            self.model_name,
            token_usage,
            confidence,
            top_score,
        )
