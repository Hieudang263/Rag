from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.rag_service import RagService


@pytest.fixture
def rag_service(mocker):
    # Patch phải bền suốt test: RagService.ask() đọc settings.rag_min_score tại
    # call-time. settings là frozen dataclass → thay cả object bằng mock (mocker
    # tự undo khi test kết thúc, không bị hết hiệu lực sớm như `with patch`).
    mock_settings = mocker.patch("app.services.rag_service.settings")
    mock_settings.rag_min_score = 0.65
    mock_settings.reranker_type = "none"
    mock_settings.ollama_url = "http://localhost:11434"
    mock_settings.ollama_llm_model = "llama3"
    mock_settings.top_k = 5
    # Unit test này nhắm đường sinh câu trả lời, không phải Semantic Cache.
    mock_settings.semantic_cache_enabled = False
    return RagService()


@pytest.mark.asyncio
async def test_guardrail_triggered_low_score(rag_service):
    """
    Case 1: top_score = 0.50 (< 0.65)
    Kỳ vọng: Chặn ngay lập tức, không gọi Ollama, trả về confidence='low'.
    """
    question = "This is a test question?"
    chunks = [
        {"chunk_id": "1", "source_file": "doc.txt", "text": "Some text", "score": 0.50}
    ]
    rag_service._search_chunks = AsyncMock(
        return_value=(
            chunks,
            [],
            {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        )
    )

    with patch(
        "app.services.rag_service.HttpClientManager"
    ) as mock_http_client_manager:
        mock_client = AsyncMock()
        mock_http_client_manager.get_client.return_value = mock_client

        (
            answer,
            sources,
            latency_ms,
            model_name,
            token_usage,
            confidence,
            top_score,
            sub_queries,
        ) = await rag_service.ask(question)

        # Kiểm tra kết quả guardrail
        assert "Không tìm thấy thông tin đủ tin cậy" in answer
        assert len(sources) == 0
        assert confidence == "low"
        assert top_score == 0.50
        assert token_usage["total_tokens"] == 0

        # Đảm bảo Ollama KHÔNG BỊ GỌI
        mock_client.post.assert_not_called()


@pytest.mark.asyncio
async def test_guardrail_normal_flow(rag_service):
    """
    Case 2: top_score = 0.85 (> 0.65)
    Kỳ vọng: Tiếp tục gọi Ollama bình thường, trả về confidence='high'.
    """
    question = "Valid question?"
    chunks = [
        {
            "chunk_id": "2",
            "source_file": "doc2.txt",
            "text": "Valid text",
            "score": 0.85,
        }
    ]
    rag_service._search_chunks = AsyncMock(
        return_value=(
            chunks,
            [],
            {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        )
    )

    mock_response = MagicMock()
    mock_response.json.return_value = {
        "response": "Valid answer",
        "prompt_eval_count": 10,
        "eval_count": 20,
    }
    mock_response.raise_for_status = MagicMock()

    with patch(
        "app.services.rag_service.HttpClientManager"
    ) as mock_http_client_manager:
        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_response)
        mock_http_client_manager.get_client.return_value = mock_client

        (
            answer,
            sources,
            latency_ms,
            model_name,
            token_usage,
            confidence,
            top_score,
            sub_queries,
        ) = await rag_service.ask(question, include_footer=False)

        assert answer == "Valid answer"
        assert len(sources) == 1
        assert confidence == "high"
        assert top_score == 0.85
        assert token_usage["total_tokens"] == 30

        # Đảm bảo Ollama ĐƯỢC GỌI
        mock_client.post.assert_called_once()


@pytest.mark.asyncio
async def test_guardrail_boundary_value(rag_service):
    """
    Case 3: top_score = 0.65 (== RAG_MIN_SCORE)
    Kỳ vọng: Điểm vừa đủ, vẫn đi tiếp gọi Ollama, trả về confidence='medium'.
    (Vì < 0.8 thì là medium theo logic ở rag_service)
    """
    question = "Boundary question?"
    chunks = [
        {
            "chunk_id": "3",
            "source_file": "doc3.txt",
            "text": "Boundary text",
            "score": 0.65,
        }
    ]
    rag_service._search_chunks = AsyncMock(
        return_value=(
            chunks,
            [],
            {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        )
    )

    mock_response = MagicMock()
    mock_response.json.return_value = {
        "response": "Boundary answer",
        "prompt_eval_count": 5,
        "eval_count": 15,
    }
    mock_response.raise_for_status = MagicMock()

    with patch(
        "app.services.rag_service.HttpClientManager"
    ) as mock_http_client_manager:
        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_response)
        mock_http_client_manager.get_client.return_value = mock_client

        (
            answer,
            sources,
            latency_ms,
            model_name,
            token_usage,
            confidence,
            top_score,
            sub_queries,
        ) = await rag_service.ask(question, include_footer=False)

        assert answer == "Boundary answer"
        assert len(sources) == 1
        assert confidence == "medium"
        assert top_score == 0.65

        # Đảm bảo Ollama ĐƯỢC GỌI
        mock_client.post.assert_called_once()
