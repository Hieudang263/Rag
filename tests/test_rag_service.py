from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.services.rag_service import RagService


@pytest.fixture
def rag_service():
    with patch("app.services.rag_service.settings") as mock_settings:
        mock_settings.ollama_url = "http://localhost:11434"
        mock_settings.model_name = "llama3"
        mock_settings.top_k = 5
        service = RagService()
        return service


def test_estimate_token_count(rag_service):
    assert rag_service._estimate_token_count(None) == 0
    assert rag_service._estimate_token_count("") == 0
    assert rag_service._estimate_token_count("1234") == 1
    assert rag_service._estimate_token_count("12345678") == 2


def test_truncate_context_under_limit(rag_service):
    chunks = [
        {
            "chunk_id": "1",
            "source_file": "file1.txt",
            "text": "A" * 400,
            "score": 0.9,
        },  # 100 tokens
        {
            "chunk_id": "2",
            "source_file": "file2.txt",
            "text": "B" * 400,
            "score": 0.8,
        },  # 100 tokens
    ]
    question = "test question"

    truncated, tokens = rag_service.truncate_context(chunks, question, max_tokens=3000)

    assert len(truncated) == 2
    assert truncated[0]["chunk_id"] == "1"
    assert truncated[1]["chunk_id"] == "2"
    assert tokens < 3000


def test_truncate_context_over_limit(rag_service):
    # Base tokens (System + Question) is around 80 tokens (320 chars)
    # Let's create chunks that easily exceed 3000 tokens when combined
    chunks = [
        {
            "chunk_id": "1",
            "source_file": "file1.txt",
            "text": "A" * 8000,
            "score": 0.9,
        },  # 2000 tokens
        {
            "chunk_id": "2",
            "source_file": "file2.txt",
            "text": "B" * 8000,
            "score": 0.8,
        },  # 2000 tokens
        {
            "chunk_id": "3",
            "source_file": "file3.txt",
            "text": "C" * 8000,
            "score": 0.7,
        },  # 2000 tokens
    ]
    question = "test question"

    truncated, tokens = rag_service.truncate_context(chunks, question, max_tokens=3000)

    # Only the first chunk should be kept
    assert len(truncated) == 1
    assert truncated[0]["chunk_id"] == "1"
    assert tokens <= 3000


@pytest.mark.asyncio
async def test_ask_success(rag_service):
    question = "What is this?"
    chunks = [
        {
            "chunk_id": "1",
            "source_file": "doc.txt",
            "text": "Context text",
            "score": 0.95,
        }
    ]

    # Mock internal search to avoid Qdrant calls
    rag_service._search_chunks = AsyncMock(return_value=chunks)

    # Mock httpx.AsyncClient
    mock_response = MagicMock()
    mock_response.json.return_value = {
        "model": "llama3",
        "created_at": "2023-08-04T19:22:45.499127Z",
        "response": "This is the answer.",
        "done": True,
        "context": [1, 2, 3],
        "total_duration": 5043500667,
        "load_duration": 5025959,
        "prompt_eval_count": 26,
        "prompt_eval_duration": 325953000,
        "eval_count": 290,
        "eval_duration": 4709213000,
    }
    mock_response.raise_for_status = MagicMock()

    # Setup async context manager for httpx.AsyncClient
    mock_client = AsyncMock()
    mock_client.post = AsyncMock(return_value=mock_response)
    mock_client.__aenter__.return_value = mock_client
    mock_client.__aexit__.return_value = None

    with patch(
        "app.services.rag_service.HttpClientManager"
    ) as mock_http_client_manager:
        mock_http_client_manager.get_client.return_value = mock_client
        answer, sources, latency_ms, model_name, token_usage, confidence, top_score = (
            await rag_service.ask(question)
        )

        assert answer == "This is the answer."
        assert len(sources) == 1
        assert sources[0]["chunk_id"] == "1"
        assert latency_ms > 0
        assert model_name == rag_service.model_name
        assert token_usage["prompt_tokens"] == 26
        assert token_usage["completion_tokens"] == 290
        assert token_usage["total_tokens"] == 316
        assert confidence == "high"
        assert top_score == 0.95

        # Verify httpx client was called correctly
        mock_client.post.assert_called_once()
        call_args = mock_client.post.call_args
        assert call_args[0][0] == f"{rag_service.ollama_url}/api/generate"
        assert "prompt" in call_args[1]["json"]
        assert "model" in call_args[1]["json"]
        assert call_args[1]["json"]["stream"] is False


@pytest.mark.asyncio
async def test_ask_api_error(rag_service):
    question = "What is this?"
    chunks = [
        {
            "chunk_id": "1",
            "source_file": "doc.txt",
            "text": "Context text",
            "score": 0.95,
        }
    ]

    rag_service._search_chunks = AsyncMock(return_value=chunks)

    mock_client = AsyncMock()
    mock_client.post = AsyncMock(side_effect=httpx.TimeoutException("Timeout"))
    mock_client.__aenter__.return_value = mock_client
    mock_client.__aexit__.return_value = None

    with patch(
        "app.services.rag_service.HttpClientManager"
    ) as mock_http_client_manager:
        mock_http_client_manager.get_client.return_value = mock_client
        with pytest.raises(RuntimeError, match="Ollama generation failed: Timeout"):
            await rag_service.ask(question)
