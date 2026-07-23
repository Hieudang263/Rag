import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    # --- Infrastructure URLs ---
    qdrant_url: str = os.getenv("QDRANT_URL", "http://qdrant:6333")
    ollama_url: str = os.getenv("OLLAMA_URL", "http://ollama:11434")
    redis_url: str = os.getenv("REDIS_URL", "redis://localhost:6379/0")

    # --- Model & Collection ---
    ollama_llm_model: str = os.getenv("OLLAMA_LLM_MODEL", "llama3.2")
    ollama_embed_model: str = os.getenv("OLLAMA_EMBED_MODEL", "nomic-embed-text")
    collection_name: str = os.getenv("COLLECTION_NAME", "documents")

    # --- Chunking ---
    chunk_size: int = int(os.getenv("CHUNK_SIZE", "1000"))
    chunk_overlap: int = int(os.getenv("CHUNK_OVERLAP", "150"))
    chunk_strategy: str = os.getenv("CHUNK_STRATEGY", "recursive")

    # --- Vector ---
    vector_size: int = int(os.getenv("VECTOR_SIZE", "768"))

    # --- Retrieval ---
    top_k: int = int(os.getenv("TOP_K", "5"))
    rag_min_score: float = float(os.getenv("RAG_MIN_SCORE", "0.65"))

    # --- Hybrid Search (dense + sparse BM25, hợp nhất bằng RRF) ---
    hybrid_enabled: bool = os.getenv("HYBRID_ENABLED", "true").lower() == "true"
    # Số ứng viên lấy ra từ mỗi nhánh (dense/sparse) trước khi fusion RRF.
    hybrid_prefetch_limit: int = int(os.getenv("HYBRID_PREFETCH_LIMIT", "20"))
    # Hằng số k của Reciprocal Rank Fusion.
    rrf_k: int = int(os.getenv("RRF_K", "60"))

    # --- Reranking (Pluggable Strategy: onnx | cohere | none) ---
    reranker_type: str = os.getenv("RERANKER_TYPE", "onnx").lower()
    # Số ứng viên lấy từ hybrid search để đưa vào reranker (rồi cắt còn top_k).
    rerank_top_n: int = int(os.getenv("RERANK_TOP_N", "20"))
    onnx_reranker_model: str = os.getenv(
        "ONNX_RERANKER_MODEL", "BAAI/bge-reranker-base"
    )
    cohere_api_key: str = os.getenv("COHERE_API_KEY", "")
    cohere_reranker_model: str = os.getenv(
        "COHERE_RERANKER_MODEL", "rerank-multilingual-v3.0"
    )

    # --- RAG Triad Evaluation (LLM-judge chấm điểm ngầm định kỳ) ---
    eval_enabled: bool = os.getenv("EVAL_ENABLED", "true").lower() == "true"
    eval_sample_size: int = int(os.getenv("EVAL_SAMPLE_SIZE", "5"))
    eval_interval_seconds: int = int(os.getenv("EVAL_INTERVAL_SECONDS", "900"))
    eval_buffer_maxlen: int = int(os.getenv("EVAL_BUFFER_MAXLEN", "200"))
    # Tham số BM25 cho sparse encoder (IDF do Qdrant tính qua modifier=idf).
    bm25_k1: float = float(os.getenv("BM25_K1", "1.5"))
    bm25_b: float = float(os.getenv("BM25_B", "0.75"))
    bm25_avgdl: float = float(os.getenv("BM25_AVGDL", "256"))

    # --- Ingestion ---
    ingest_folder: str = os.getenv("INGEST_FOLDER", "/app/data/inbox")

    # --- Google Drive Sync ---
    gdrive_enabled: bool = os.getenv("GDRIVE_ENABLED", "false").lower() == "true"
    gdrive_folder_id: str = os.getenv("GDRIVE_FOLDER_ID", "")
    gdrive_credentials_path: str = os.getenv(
        "GDRIVE_CREDENTIALS_PATH", "capable-pixel-502006-s9-9c063f70552b.json"
    )
    gdrive_service_account_json: str = os.getenv("GDRIVE_SERVICE_ACCOUNT_JSON", "")
    gdrive_sync_interval_minutes: int = int(
        os.getenv("GDRIVE_SYNC_INTERVAL_MINUTES", "30")
    )

    # --- OCR ---
    ocr_enabled: bool = os.getenv("OCR_ENABLED", "true").lower() == "true"
    ocr_languages: str = os.getenv("OCR_LANGUAGES", "vie+eng")
    ocr_dpi: int = int(os.getenv("OCR_DPI", "400"))
    ocr_preprocess: bool = os.getenv("OCR_PREPROCESS", "true").lower() == "true"
    ocr_binarize: bool = os.getenv("OCR_BINARIZE", "false").lower() == "true"
    ocr_psm: int = int(os.getenv("OCR_PSM", "3"))
    ocr_oem: int = int(os.getenv("OCR_OEM", "1"))

    # --- API Server ---
    api_host: str = os.getenv("API_HOST", "0.0.0.0")
    api_port: int = int(os.getenv("API_PORT", "8000"))

    # --- Kafka (Event-Driven Ingestion) ---
    kafka_bootstrap_servers: str = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092")
    kafka_topic_ingestion: str = os.getenv(
        "KAFKA_TOPIC_INGESTION", "document-ingestion-events"
    )
    kafka_topic_dlq: str = os.getenv("KAFKA_TOPIC_DLQ", "document-ingestion-dlq")
    kafka_consumer_group: str = os.getenv("KAFKA_CONSUMER_GROUP", "ingestion-group")

    # --- Conversational RAG ---
    # rag_min_score đã khai báo ở mục Retrieval (default 0.65) — không lặp lại.
    multi_query_word_threshold: int = int(os.getenv("MULTI_QUERY_WORD_THRESHOLD", "10"))
    chat_session_ttl: int = int(os.getenv("CHAT_SESSION_TTL", "1800"))  # 30 minutes
    chat_max_turns: int = int(os.getenv("CHAT_MAX_TURNS", "10"))  # Keep 10 turns max
    chat_window_size: int = int(
        os.getenv("CHAT_WINDOW_SIZE", "5")
    )  # Use last 5 turns for LLM prompt

    def __post_init__(self):
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError(
                f"chunk_overlap ({self.chunk_overlap}) must be "
                f"strictly less than chunk_size ({self.chunk_size})"
            )


settings = Settings()
