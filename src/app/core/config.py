import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    qdrant_url: str = os.getenv("QDRANT_URL", "http://qdrant:6333")
    ollama_url: str = os.getenv("OLLAMA_URL", "http://ollama:11434")
    model_name: str = os.getenv("MODEL_NAME", "llama3.2")
    api_host: str = os.getenv("API_HOST", "0.0.0.0")
    api_port: int = int(os.getenv("API_PORT", "8000"))


settings = Settings()
