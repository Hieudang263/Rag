import pytest

from app.schemas.search import SearchResultItem
from app.services.rag_service import RAGService


@pytest.fixture
def rag_service(mocker):
    service = RAGService()
    # Mock MultiQueryService.retrieve_and_merge
    mocker.patch.object(service.multi_query, "retrieve_and_merge")
    # Mock OllamaClient
    mocker.patch("app.services.rag_service.OllamaClient")
    return service


def test_guardrail_blocks_low_score(rag_service, mocker):
    # Prepare chunks with scores strictly lower than threshold (e.g. 0.5)
    chunks = [
        SearchResultItem(
            chunk_id="1",
            doc_id="doc1",
            source_file="file1.txt",
            score=0.4,
            excerpt="Low score excerpt",
            metadata={},
        )
    ]
    sub_queries = ["test"]
    mq_token_usage = {"prompt_tokens": 10, "completion_tokens": 15, "total_tokens": 25}

    rag_service.multi_query.retrieve_and_merge.return_value = (
        chunks,
        sub_queries,
        mq_token_usage,
    )

    # Run ask
    result = rag_service.ask(question="test question")

    # Assertions
    assert result["answer"] == "Tôi không tìm thấy thông tin này trong tài liệu."
    assert result["is_error"] is False
    assert result["sources"] == []
    # Ollama Client should NOT be called
    assert not mocker.patch("app.services.rag_service.OllamaClient").called
    # Ensure token usage matches mq_token_usage since generation was skipped
    assert result["token_usage"] == mq_token_usage


def test_token_usage_merged(rag_service, mocker):
    # Prepare chunks with good scores
    chunks = [
        SearchResultItem(
            chunk_id="2",
            doc_id="doc2",
            source_file="file2.txt",
            score=0.8,
            excerpt="Good score excerpt",
            metadata={},
        )
    ]
    sub_queries = ["test"]
    mq_token_usage = {"prompt_tokens": 10, "completion_tokens": 15, "total_tokens": 25}
    rag_service.multi_query.retrieve_and_merge.return_value = (
        chunks,
        sub_queries,
        mq_token_usage,
    )

    # Mock generation step
    gen_answer = "Real answer"
    gen_token_usage = {
        "prompt_tokens": 100,
        "completion_tokens": 50,
        "total_tokens": 150,
    }
    mocker.patch.object(
        rag_service, "_call_ollama_generate", return_value=(gen_answer, gen_token_usage)
    )

    result = rag_service.ask(question="test question")

    assert result["answer"] == gen_answer
    assert result["is_error"] is False
    assert result["token_usage"]["prompt_tokens"] == 110
    assert result["token_usage"]["completion_tokens"] == 65
    assert result["token_usage"]["total_tokens"] == 175
