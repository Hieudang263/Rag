"""
RAG Controller – xử lý logic cho /rag/ask.
"""

from __future__ import annotations

from app.clients.qdrant_client import QdrantClient
from app.schemas.rag import RagAskResponse

EMPTY_INDEX_MESSAGE = "Chưa có tài liệu, vui lòng POST /ingest/run trước"


def ask(question: str, top_k: int) -> RagAskResponse:
    vectors_count = QdrantClient().count_points()

    if vectors_count == 0:
        return RagAskResponse(
            answer=EMPTY_INDEX_MESSAGE,
            confidence="no_data",
            sources=[],
        )

    # TODO: phần retrieve + build context + gọi Ollama (task RAG chính) sẽ nối vào đây.
    raise NotImplementedError("RAG pipeline chưa được implement — chỉ mới xử lý empty-index case.")