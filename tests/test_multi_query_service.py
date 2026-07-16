import unicodedata

import pytest

from app.services.multi_query_service import MultiQueryService


@pytest.fixture
def mq_service(mocker):
    # Mock Qdrant and Embedder so we don't need real services
    mocker.patch("app.services.multi_query_service.OllamaEmbedder")
    mocker.patch("app.services.multi_query_service.QdrantClient")
    service = MultiQueryService()
    # Mock settings
    service.word_threshold = 15
    return service


def test_should_expand(mq_service):
    assert (
        mq_service.should_expand(
            "Đây là một câu hỏi rất dài và có hơn mười lăm chữ nên sẽ trả về true để kích hoạt expand"
        )
        is True
    )
    assert mq_service.should_expand("Câu hỏi ngắn") is False


def test_sub_query_deduplication_and_fallback(mq_service, mocker):
    query = "Hướng dẫn tính điểm"
    nfd_duplicate = unicodedata.normalize("NFD", "Hướng dẫn tính điểm")

    raw_sub_queries = [
        "hướng dẫn tính điểm",  # Trùng câu gốc
        nfd_duplicate,  # Trùng câu gốc, NFD format
        "Cách tính điểm thi",  # Câu mới
    ]

    mocker.patch.object(
        mq_service, "generate_sub_queries", return_value=(raw_sub_queries, {})
    )
    mock_retrieve = mocker.patch.object(mq_service, "_retrieve_single", return_value=[])
    mocker.patch.object(mq_service, "should_expand", return_value=True)

    mq_service.retrieve_and_merge(query, top_k=5)

    assert mock_retrieve.call_count == 2

    called_queries = [call.args[0] for call in mock_retrieve.call_args_list]
    assert "Cách tính điểm thi" in called_queries
    assert query in called_queries


def test_sub_query_zero_fallback(mq_service, mocker):
    query = "Hướng dẫn tính điểm"

    raw_sub_queries = ["Hướng dẫn tính điểm", "hướng dẫn tính điểm "]

    mocker.patch.object(
        mq_service, "generate_sub_queries", return_value=(raw_sub_queries, {})
    )
    mock_retrieve = mocker.patch.object(mq_service, "_retrieve_single", return_value=[])
    mocker.patch.object(mq_service, "should_expand", return_value=True)

    mq_service.retrieve_and_merge(query, top_k=5)

    assert mock_retrieve.call_count == 1
    assert mock_retrieve.call_args_list[0].args[0] == query
