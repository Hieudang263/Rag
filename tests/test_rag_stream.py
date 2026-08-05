"""
Unit test cho RagService.ask_stream — generator streaming SSE (/rag/stream).

ask_stream là generator ĐỒNG BỘ nên không cần pytest-asyncio. Ta mock:
  - self.multi_query.retrieve_and_merge (khâu retrieve)
  - OllamaClient.stream_generate (khâu LLM stream)
  - MemoryService (lưu hội thoại)
để kiểm tra logic ghép SSE, guardrail và xử lý lỗi mà không cần Ollama/Redis thật.
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import pytest

from app.schemas.search import SearchResultItem
from app.services.rag_service import RagService


def _make_result(score: float, chunk_id: str = "c1") -> SearchResultItem:
    return SearchResultItem(
        chunk_id=chunk_id,
        doc_id="d1",
        source_file="policy.txt",
        score=score,
        excerpt="Nội dung tài liệu mẫu.",
    )


def _parse_sse(lines: list[str]) -> list[dict]:
    """Tách các event 'data: {...}' thành list dict."""
    events = []
    for raw in lines:
        for part in raw.splitlines():
            if part.startswith("data: "):
                events.append(json.loads(part[len("data: ") :]))
    return events


@pytest.fixture
def rag_service():
    # PHẢI dùng `yield` chứ không `return`: `return` bên trong `with` thoát
    # context manager ngay khi fixture trả về, khiến patch settings hết hiệu lực
    # trước cả khi test chạy — test sẽ đọc settings THẬT và gọi mạng thật.
    with patch("app.services.rag_service.settings") as mock_settings:
        mock_settings.ollama_url = "http://localhost:11434"
        mock_settings.ollama_llm_model = "llama3"
        mock_settings.top_k = 5
        mock_settings.rag_min_score = 0.5
        # Cần thiết vì _min_score_threshold() đọc 2 field này tại call-time;
        # thiếu thì MagicMock lọt vào phép so sánh số và ném TypeError.
        mock_settings.reranker_type = "none"
        mock_settings.rag_min_rerank_score = 0.5
        # Unit test này nhắm đường sinh câu trả lời, không phải Semantic Cache.
        mock_settings.semantic_cache_enabled = False
        service = RagService()
        service.multi_query = MagicMock()
        yield service


def test_ask_stream_yields_chunks_then_final_with_sources(rag_service):
    """Luồng bình thường: yield từng token, event cuối có is_final + sources +
    token_usage; MemoryService.add_turn được gọi khi có session_id."""
    rag_service.multi_query.retrieve_and_merge.return_value = (
        [_make_result(0.9)],
        ["sub-query-1"],
        {"prompt_tokens": 10, "completion_tokens": 0, "total_tokens": 10},
    )

    stream_chunks = [
        {"response": "Xin ", "done": False},
        {"response": "chào", "done": False},
        {"response": "", "done": True, "prompt_eval_count": 20, "eval_count": 7},
    ]

    with (
        patch(
            "app.services.rag_service.OllamaClient.stream_generate",
            return_value=iter(stream_chunks),
        ),
        patch("app.services.memory_service.MemoryService") as mock_mem,
    ):
        out = list(
            rag_service.ask_stream(
                question="Chính sách nghỉ phép?",
                session_id="sess-1",
                history=None,
                top_k=5,
            )
        )

    events = _parse_sse(out)

    # 2 token thường + 1 chunk citation footer (is_final=False) + 1 event final
    non_final = [e for e in events if not e.get("is_final")]
    final = [e for e in events if e.get("is_final")]
    assert [e["content"] for e in non_final[:2]] == ["Xin ", "chào"]
    assert len(non_final) == 3
    assert "📌 Trích dẫn" in non_final[2]["content"]
    assert len(final) == 1

    final_ev = final[0]
    assert final_ev["sources"][0]["source_file"] == "policy.txt"
    assert final_ev["sub_queries"] == ["sub-query-1"]
    # token gộp: prompt 10(mq)+20(gen)=30, completion 0+7=7, total=37
    assert final_ev["token_usage"]["prompt_tokens"] == 30
    assert final_ev["token_usage"]["completion_tokens"] == 7
    assert final_ev["token_usage"]["total_tokens"] == 37

    # Lưu hội thoại đúng nội dung đã ghép ("Xin chào" + citation footer)
    mock_mem.return_value.add_turn.assert_called_once()
    saved_args = mock_mem.return_value.add_turn.call_args[0]
    assert saved_args[0] == "sess-1"
    assert saved_args[2].startswith("Xin chào")
    assert "📌 Trích dẫn" in saved_args[2]


def test_ask_stream_guardrail_blocks_low_score(rag_service):
    """Điểm cao nhất < rag_min_score → chỉ trả 1 event final với câu từ chối,
    sources rỗng, KHÔNG gọi LLM."""
    rag_service.multi_query.retrieve_and_merge.return_value = (
        [_make_result(0.2)],
        [],
        {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
    )

    with (
        patch("app.services.rag_service.OllamaClient.stream_generate") as mock_stream,
        patch("app.services.memory_service.MemoryService") as mock_mem,
    ):
        out = list(rag_service.ask_stream(question="Câu hỏi lạ", session_id="sess-2"))

    mock_stream.assert_not_called()  # không được gọi LLM khi bị guardrail chặn

    events = _parse_sse(out)
    assert len(events) == 1
    assert events[0]["is_final"] is True
    assert events[0]["sources"] == []
    assert "không tìm thấy" in events[0]["content"].lower()
    mock_mem.return_value.add_turn.assert_called_once()


def test_ask_stream_handles_llm_error_gracefully(rag_service):
    """LLM stream raise giữa chừng → yield event lỗi is_error=True, không vỡ generator."""
    rag_service.multi_query.retrieve_and_merge.return_value = (
        [_make_result(0.9)],
        [],
        {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
    )

    def _boom(_payload):
        yield {"response": "một phần", "done": False}
        raise RuntimeError("Ollama sập")

    with (
        patch(
            "app.services.rag_service.OllamaClient.stream_generate", side_effect=_boom
        ),
        patch("app.services.memory_service.MemoryService"),
    ):
        out = list(rag_service.ask_stream(question="Hỏi gì đó"))

    events = _parse_sse(out)
    assert any(e.get("is_error") for e in events)
    error_ev = [e for e in events if e.get("is_error")][0]
    assert error_ev["is_final"] is True


def test_ask_stream_without_session_does_not_save(rag_service):
    """Không có session_id → không lưu Redis (tránh lộ dữ liệu ẩn danh)."""
    rag_service.multi_query.retrieve_and_merge.return_value = (
        [_make_result(0.9)],
        [],
        {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
    )
    stream_chunks = [
        {"response": "ok", "done": False},
        {"response": "", "done": True, "prompt_eval_count": 1, "eval_count": 1},
    ]

    with (
        patch(
            "app.services.rag_service.OllamaClient.stream_generate",
            return_value=iter(stream_chunks),
        ),
        patch("app.services.memory_service.MemoryService") as mock_mem,
    ):
        list(rag_service.ask_stream(question="Hỏi", session_id=None))

    mock_mem.return_value.add_turn.assert_not_called()
