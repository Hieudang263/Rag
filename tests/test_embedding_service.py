from unittest.mock import patch

import pytest

from app.core.config import settings
from app.services.embedding_service import OllamaEmbedder


@patch("app.services.embedding_service.OllamaClient")
def test_ollama_embedder_uses_embed_model(mock_client):
    expected_model = settings.ollama_embed_model
    mock_client.call_with_retry.return_value = {"embedding": [0.1, 0.2, 0.3]}

    embedder = OllamaEmbedder()
    text = "Hello world"
    embedding = embedder.embed(text)

    # Check the result
    assert embedding == [0.1, 0.2, 0.3]

    # Verify endpoint + payload (service dùng OllamaClient/httpx, không phải urlopen)
    mock_client.call_with_retry.assert_called_once()
    endpoint, payload = mock_client.call_with_retry.call_args[0]
    assert endpoint == "/api/embeddings"
    assert payload["model"] == expected_model
    expected_prompt = f"search_document: {text}" if "nomic" in expected_model else text
    assert payload["prompt"] == expected_prompt


@patch("app.services.embedding_service.OllamaClient")
def test_embed_batch_calls_batch_endpoint_and_returns_vectors(mock_client):
    """embed_batch phải gọi /api/embed với 'input' là cả danh sách text và
    trả về đúng danh sách vector tương ứng."""
    texts = ["câu một", "câu hai", "câu ba"]
    fake_embeddings = [[0.1, 0.2], [0.3, 0.4], [0.5, 0.6]]
    mock_client.call_with_retry.return_value = {"embeddings": fake_embeddings}

    embedder = OllamaEmbedder()
    result = embedder.embed_batch(texts)

    assert result == fake_embeddings

    # Gọi đúng endpoint batch, đúng payload (input là list, KHÔNG phải prompt)
    mock_client.call_with_retry.assert_called_once()
    endpoint, payload = mock_client.call_with_retry.call_args[0]
    assert endpoint == "/api/embed"
    assert payload["model"] == settings.ollama_embed_model
    assert payload["input"] == texts


@patch("app.services.embedding_service.OllamaClient")
def test_embed_batch_raises_on_count_mismatch(mock_client):
    """Nếu Ollama trả về số vector != số text → phải raise RuntimeError,
    tránh việc gán nhầm vector cho chunk khác (data corruption)."""
    texts = ["a", "b", "c"]
    mock_client.call_with_retry.return_value = {"embeddings": [[0.1], [0.2]]}  # thiếu 1

    embedder = OllamaEmbedder()
    with pytest.raises(RuntimeError, match="batch embedding"):
        embedder.embed_batch(texts)


@patch("app.services.embedding_service.OllamaClient")
def test_embed_batch_raises_on_empty_result(mock_client):
    """Ollama trả về rỗng → RuntimeError, không trả list rỗng âm thầm."""
    mock_client.call_with_retry.return_value = {"embeddings": []}

    embedder = OllamaEmbedder()
    with pytest.raises(RuntimeError):
        embedder.embed_batch(["x"])
