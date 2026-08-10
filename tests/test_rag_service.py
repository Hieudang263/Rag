from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.services.rag_service import RagService


@pytest.fixture
def rag_service():
    # PHẢI dùng `yield` chứ không `return`: `return` bên trong `with` thoát
    # context manager ngay khi fixture trả về, khiến patch settings hết hiệu lực
    # trước cả khi test chạy — test sẽ đọc settings THẬT và gọi mạng thật.
    with patch("app.services.rag_service.settings") as mock_settings:
        mock_settings.ollama_url = "http://localhost:11434"
        mock_settings.model_name = "llama3"
        mock_settings.top_k = 5
        mock_settings.rag_min_score = 0.5
        # Cần thiết vì _min_score_threshold() đọc 2 field này tại call-time;
        # thiếu thì MagicMock lọt vào phép so sánh số và ném TypeError.
        mock_settings.reranker_type = "none"
        mock_settings.rag_min_rerank_score = 0.5
        # Unit test này nhắm đường sinh câu trả lời, không phải Semantic Cache.
        mock_settings.semantic_cache_enabled = False
        yield RagService()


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
    sub_queries = ["What is this?"]
    mq_token = {"prompt_tokens": 10, "completion_tokens": 15, "total_tokens": 25}

    # Mock internal search to avoid Qdrant calls
    rag_service._search_chunks = AsyncMock(return_value=(chunks, sub_queries, mq_token))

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

        assert answer == "This is the answer."
        assert len(sources) == 1
        assert sources[0]["chunk_id"] == "1"
        assert latency_ms > 0
        assert model_name == rag_service.model_name
        assert token_usage["prompt_tokens"] == 36
        assert token_usage["completion_tokens"] == 305
        assert token_usage["total_tokens"] == 341
        assert confidence == "high"
        assert top_score == 0.95
        assert sub_queries == ["What is this?"]

        mock_client.post.assert_called_once()
        assert "options" not in mock_client.post.call_args.kwargs["json"]


@pytest.mark.asyncio
async def test_ask_passes_temperature_and_top_p_as_options(rag_service):
    """temperature/top_p (None mặc định, giữ hành vi cũ) → payload["options"]
    khi có giá trị — dùng để tách Pro (temperature thấp, bám tài liệu) khỏi
    Flash (None = mặc định Ollama) ở openai_compat.py."""
    chunks = [
        {
            "chunk_id": "1",
            "source_file": "doc.txt",
            "text": "Context text",
            "score": 0.95,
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
    mock_response.json.return_value = {"response": "ok"}
    mock_response.raise_for_status = MagicMock()

    mock_client = AsyncMock()
    mock_client.post = AsyncMock(return_value=mock_response)

    with patch(
        "app.services.rag_service.HttpClientManager"
    ) as mock_http_client_manager:
        mock_http_client_manager.get_client.return_value = mock_client
        await rag_service.ask("q", include_footer=False, temperature=0.3, top_p=0.9)

    sent_payload = mock_client.post.call_args.kwargs["json"]
    assert sent_payload["options"] == {"temperature": 0.3, "top_p": 0.9}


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
    sub_queries = ["What is this?"]
    mq_token = {"prompt_tokens": 10, "completion_tokens": 15, "total_tokens": 25}

    rag_service._search_chunks = AsyncMock(return_value=(chunks, sub_queries, mq_token))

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


def test_truncate_context_huge_history_keeps_at_least_one_chunk(rag_service):
    """Sửa 2: Đảm bảo giữ ít nhất 1 chunk (bị cắt nhỏ) khi history ngốn sạch token."""
    chunks = [
        {
            "chunk_id": "1",
            "source_file": "doc.txt",
            "text": "Very long context text here " * 500,
            "score": 0.9,
        },
        {
            "chunk_id": "2",
            "source_file": "doc2.txt",
            "text": "Context 2 " * 500,
            "score": 0.8,
        },
    ]
    # History giả khổng lồ, ngốn sạch toàn bộ 3000 max_tokens
    history = [{"role": "user", "content": "Huge history " * 1000}]

    truncated, tokens = rag_service.truncate_context(
        chunks, "question", history, max_tokens=3000
    )

    # Phải giữ lại được 1 chunk (nhánh cứu hộ) thay vì 0 chunk như trước đây
    assert len(truncated) == 1
    assert truncated[0]["chunk_id"] == "1"
    # Text của chunk đó phải bị cắt ngắn bớt để vừa budget
    assert len(truncated[0]["text"]) < len(chunks[0]["text"])
    assert len(truncated[0]["text"]) > 0


@pytest.mark.asyncio
async def test_ask_uses_same_trimmed_history_for_truncate_and_prompt(rag_service):
    """Sửa 2 & 3: Đảm bảo ask() truyền cùng biến history đã cắt cho truncate_context và build_prompt."""
    question = "What is this?"
    chunks = [
        {
            "chunk_id": "1",
            "source_file": "doc.txt",
            "text": "Context text",
            "score": 0.95,
        }
    ]
    sub_queries = ["What is this?"]
    mq_token = {"prompt_tokens": 10, "completion_tokens": 15, "total_tokens": 25}

    rag_service._search_chunks = AsyncMock(return_value=(chunks, sub_queries, mq_token))

    # Mock api call
    mock_response = MagicMock()
    mock_response.json.return_value = {"response": "ok"}
    mock_response.raise_for_status = MagicMock()
    mock_client = AsyncMock()
    mock_client.post = AsyncMock(return_value=mock_response)
    mock_client.__aenter__.return_value = mock_client
    mock_client.__aexit__.return_value = None

    history = [{"role": "user", "content": "Long old message " * 1000}]

    with (
        patch("app.services.rag_service.HttpClientManager") as mock_http_client_manager,
        patch.object(
            rag_service, "truncate_context", wraps=rag_service.truncate_context
        ) as spy_truncate,
        patch.object(
            rag_service, "build_prompt", wraps=rag_service.build_prompt
        ) as spy_build_prompt,
    ):

        mock_http_client_manager.get_client.return_value = mock_client
        await rag_service.ask(question, history=history, include_footer=False)

        # Kiểm tra hai hàm này đều được gọi
        spy_truncate.assert_called_once()
        spy_build_prompt.assert_called_once()

        # Lấy tham số history truyền vào 2 hàm
        history_in_truncate = (
            spy_truncate.call_args.kwargs.get("history")
            or spy_truncate.call_args.args[2]
        )
        history_in_build = (
            spy_build_prompt.call_args.kwargs.get("history")
            or spy_build_prompt.call_args.args[2]
        )

        # Hai history truyền vào PHẢI LÀ CÙNG MỘT đối tượng / có cùng giá trị (đã được cắt)
        assert history_in_truncate == history_in_build
        # Và history này phải ngắn hơn history truyền vào ban đầu
        assert (
            len(history_in_truncate) < len(history)
            or len(history_in_truncate[0]["content"]) < len(history[0]["content"])
            or history_in_truncate == []
        )
