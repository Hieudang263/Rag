import json
from unittest.mock import MagicMock, patch

from app.core.config import settings
from app.services.embedding_service import OllamaEmbedder


@patch("app.services.embedding_service.urlopen")
def test_ollama_embedder_uses_embed_model(mock_urlopen):
    expected_model = settings.ollama_embed_model

    # Mock response
    mock_resp = MagicMock()
    mock_resp.read.return_value = json.dumps({"embedding": [0.1, 0.2, 0.3]}).encode()
    mock_urlopen.return_value.__enter__.return_value = mock_resp

    embedder = OllamaEmbedder()
    text = "Hello world"
    embedding = embedder.embed(text)

    # Check the result
    assert embedding == [0.1, 0.2, 0.3]

    # Verify the request payload
    mock_urlopen.assert_called_once()
    req = mock_urlopen.call_args[0][0]
    payload = json.loads(req.data.decode())

    assert payload["model"] == expected_model
    expected_prompt = f"search_document: {text}" if "nomic" in expected_model else text
    assert payload["prompt"] == expected_prompt
