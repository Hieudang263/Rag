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
    # Timeout gọi /api/generate (giây). Máy yếu/RAM căng có thể mất >60s cho câu
    # trả lời dài — để rộng hơn mặc định cũ (60s) tránh cắt giữa chừng.
    ollama_generate_timeout: float = float(os.getenv("OLLAMA_GENERATE_TIMEOUT", "120"))
    collection_name: str = os.getenv("COLLECTION_NAME", "documents")

    # --- Chunking ---
    chunk_size: int = int(os.getenv("CHUNK_SIZE", "1000"))
    chunk_overlap: int = int(os.getenv("CHUNK_OVERLAP", "150"))
    chunk_strategy: str = os.getenv("CHUNK_STRATEGY", "recursive")
    header_keywords_path: str = os.getenv(
        "HEADER_KEYWORDS_PATH", "header_keywords.json"
    )

    # --- Vector ---
    vector_size: int = int(os.getenv("VECTOR_SIZE", "768"))

    # --- Retrieval ---
    top_k: int = int(os.getenv("TOP_K", "5"))
    rag_min_score: float = float(os.getenv("RAG_MIN_SCORE", "0.65"))
    # Ngưỡng guardrail khi reranker đang bật, áp lên sigmoid(rerank_score) —
    # cosine thô về 0.0 với chunk chỉ khớp qua nhánh sparse/BM25 (không nằm
    # trong dense prefetch), nên không dùng RAG_MIN_SCORE (thang cosine) được.
    rag_min_rerank_score: float = float(os.getenv("RAG_MIN_RERANK_SCORE", "0.5"))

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

    # --- Semantic Response Cache (cache câu trả lời theo độ tương đồng câu hỏi,
    # không phải khớp chuỗi y hệt — cache hit bỏ qua toàn bộ multi-query +
    # retrieval + rerank + lượt sinh câu trả lời, giảm tải Ollama) ---
    semantic_cache_enabled: bool = (
        os.getenv("SEMANTIC_CACHE_ENABLED", "true").lower() == "true"
    )
    # Ngưỡng cosine để tính là "cùng câu hỏi".
    #
    # ĐỪNG HẠ XUỐNG nếu chưa đo lại. Số đo thực tế trên nomic-embed-text (tiếng
    # Việt, prefix "search_query:"):
    #   Gần y hệt (khác dấu câu/hoa thường) : 0.89 - 1.00  <- muốn HIT
    #   Diễn đạt lại cùng ý                 : 0.70 - 0.84
    #   LIÊN QUAN NHƯNG KHÁC NGHĨA          : 0.75 - 0.92  <- BẮT BUỘC MISS
    #   Khác chủ đề hoàn toàn               : 0.46 - 0.58
    # Ví dụ nguy hiểm: "Cách cài Docker trên WSL?" vs "Cách gỡ Docker trên WSL?"
    # đạt 0.9191 — nghĩa ngược nhau nhưng rất giống về vector. Vùng "diễn đạt
    # lại" (0.70-0.84) CHỒNG LÊN vùng "khác nghĩa", nên không có ngưỡng nào bắt
    # được mọi câu diễn đạt lại mà vẫn an toàn. 0.95 nằm trên toàn bộ vùng nguy
    # hiểm: chấp nhận bỏ lỡ paraphrase để không bao giờ trả lời sai câu hỏi.
    semantic_cache_threshold: float = float(
        os.getenv("SEMANTIC_CACHE_THRESHOLD", "0.95")
    )
    # TTL (giây) cho 1 entry cache, mặc định 24h. Lớp bảo vệ thứ 2 bên cạnh
    # corpus_version — phòng trường hợp quên/lỡ tăng version ở đâu đó.
    semantic_cache_ttl_seconds: int = int(
        os.getenv("SEMANTIC_CACHE_TTL_SECONDS", str(24 * 3600))
    )
    # Trần thời gian cho lượt embed phục vụ tra cache. Tra cache là việc TUỲ
    # CHỌN — khi Ollama chậm/không phản hồi, phải bỏ qua nhanh thay vì cộng
    # hàng chục giây vào MỌI câu hỏi. Quá hạn = cache miss, không phải lỗi.
    semantic_cache_embed_timeout: float = float(
        os.getenv("SEMANTIC_CACHE_EMBED_TIMEOUT", "5")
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
    data_dir: str = os.getenv("DATA_DIR", "/app/data")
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
    # Near-real-time: nếu set > 0, scheduler dùng chu kỳ GIÂY này (ưu tiên hơn phút).
    # Vd 20 → poll rclone mỗi 20s. Mặc định 0 = dùng gdrive_sync_interval_minutes.
    gdrive_sync_interval_seconds: int = int(
        os.getenv("GDRIVE_SYNC_INTERVAL_SECONDS", "0")
    )
    # Ephemeral streaming: true → KHÔNG mirror toàn bộ về đĩa. Detector chỉ lsjson
    # metadata + phát event tham chiếu; worker tải-tạm từng file rồi xóa (chịu corpus
    # lớn > dung lượng đĩa). false = giữ hành vi rclone sync mirror cũ (fallback).
    gdrive_stream_mode: bool = (
        os.getenv("GDRIVE_STREAM_MODE", "false").lower() == "true"
    )
    # Thư mục tải-tạm DÙNG CHUNG cho mọi connector cần fetch-rồi-xóa (Drive stream
    # mode, S3) — worker xóa file sau embed + quét dọn lúc start.
    ingest_temp_dir: str = os.getenv("INGEST_TEMP_DIR", "/app/data/tmp_ingest")

    # --- Google Drive Push Notifications (real-time, thay poll) ---
    # true → đăng ký kênh Drive changes.watch(), Google tự gọi webhook khi có đổi
    # (near-real-time, giây) thay vì chờ chu kỳ poll. Poll cũ vẫn chạy làm lưới an
    # toàn (chu kỳ chậm hơn) phòng khi webhook bị lỡ (mạng/tunnel gián đoạn).
    gdrive_webhook_enabled: bool = (
        os.getenv("GDRIVE_WEBHOOK_ENABLED", "false").lower() == "true"
    )
    # Khi webhook BẬT, poll không cần chạy sát (20s) nữa vì webhook đã lo phần
    # near-real-time — chu kỳ này chỉ còn là lưới an toàn (phòng tunnel/webhook lỡ).
    # Khi webhook TẮT, poll vẫn dùng gdrive_sync_interval_seconds/minutes như cũ.
    gdrive_poll_fallback_seconds: int = int(
        os.getenv("GDRIVE_POLL_FALLBACK_SECONDS", "300")
    )
    # URL public HTTPS mà Google gọi vào (vd qua Cloudflare Tunnel),
    # không có dấu / cuối.
    # Rỗng → không tự đăng ký kênh được (log lỗi rõ ràng khi start).
    gdrive_webhook_base_url: str = os.getenv("GDRIVE_WEBHOOK_BASE_URL", "")
    # Secret để verify request webhook thật sự từ kênh ta đã đăng ký (chống giả mạo).
    # Rỗng → tự sinh 1 lần lúc khởi động (uuid4), chỉ tồn tại trong Redis, không cần
    # đặt tay trừ khi muốn cố định qua các lần restart.
    gdrive_webhook_token: str = os.getenv("GDRIVE_WEBHOOK_TOKEN", "")
    # TRẦN TRÊN cho chu kỳ gia hạn kênh — chu kỳ THẬT tính động theo `expiration`
    # Google trả về lúc đăng ký (xem scheduler.py::_renew_delay_seconds), vì
    # Google có thể cấp ngắn hơn nhiều so với giá trị này (quan sát thực tế:
    # mặc định chỉ ~1h nếu request không xin expiration dài hơn). Giá trị này chỉ
    # có tác dụng khi KHÔNG đọc được expiration thật (fallback) hoặc khi Google
    # cấp dài hơn cả trần này.
    gdrive_channel_renew_hours: int = int(os.getenv("GDRIVE_CHANNEL_RENEW_HOURS", "12"))
    # host:port API metrics nội bộ của cloudflared (endpoint /quicktunnel trả về
    # hostname hiện tại) — tunnel_registrar tự dò URL qua đây, KHÔNG cần dán tay.
    cloudflared_metrics_addr: str = os.getenv(
        "CLOUDFLARED_METRICS_ADDR", "cloudflared:20241"
    )
    tunnel_registrar_poll_seconds: int = int(
        os.getenv("TUNNEL_REGISTRAR_POLL_SECONDS", "10")
    )

    # --- S3 Ingestion (LocalStack local, hoặc AWS thật sau này) ---
    # true → bật vòng long-poll SQS (thay S3 Event Notification) trong scheduler.
    s3_enabled: bool = os.getenv("S3_ENABLED", "false").lower() == "true"
    # Rỗng = trỏ AWS thật (cần IAM credentials thật, KHÔNG dùng access key giả bên
    # dưới). LocalStack: http://localstack:4566 — cùng 1 boto3 client, chỉ khác
    # endpoint này, không cần đổi code khi chuyển sang AWS thật.
    s3_endpoint_url: str = os.getenv("S3_ENDPOINT_URL", "http://localstack:4566")
    s3_region: str = os.getenv("S3_REGION", "us-east-1")
    s3_bucket_name: str = os.getenv("S3_BUCKET_NAME", "documents")
    s3_queue_name: str = os.getenv("S3_QUEUE_NAME", "document-events")
    # LocalStack chấp nhận giá trị bất kỳ (không xác thực thật) — với AWS thật thì
    # đây phải là access key/secret IAM thật, KHÔNG dùng "test".
    s3_access_key_id: str = os.getenv("S3_ACCESS_KEY_ID", "test")
    s3_secret_access_key: str = os.getenv("S3_SECRET_ACCESS_KEY", "test")
    # Long-poll: receive_message BLOCK tới khi có message HOẶC hết chừng này giây —
    # KHÔNG phải chu kỳ sleep-rồi-hỏi-lại (không phải polling định kỳ).
    s3_sqs_wait_seconds: int = int(os.getenv("S3_SQS_WAIT_SECONDS", "20"))

    # --- Telegram Bot Ingestion (webhook, real-time — tái dùng hạ tầng webhook
    # Drive: webhook-receiver + cloudflared + tunnel-registrar, KHÔNG cần container
    # mới) ---
    telegram_webhook_enabled: bool = (
        os.getenv("TELEGRAM_WEBHOOK_ENABLED", "false").lower() == "true"
    )
    # Token bot từ @BotFather. KHÔNG có giá trị mặc định — bắt buộc set trong
    # .env, KHÔNG bao giờ hardcode/commit giá trị thật.
    telegram_bot_token: str = os.getenv("TELEGRAM_BOT_TOKEN", "")
    # Secret verify request thật sự từ Telegram (header X-Telegram-Bot-Api-Secret-
    # Token) — chống giả mạo, giống cơ chế GDRIVE_WEBHOOK_TOKEN. Rỗng → tự sinh
    # uuid4 lúc khởi động.
    telegram_webhook_secret: str = os.getenv("TELEGRAM_WEBHOOK_SECRET", "")
    # Lưu VĨNH VIỄN file gốc nhận từ Telegram — sibling của INGEST_FOLDER
    # (data/inbox), KHÔNG nested bên trong: file_watcher chỉ watch data/inbox
    # nên đặt ở đây tránh bị nó tự bắt lại (redundant với event connector đã
    # tự phát), đồng thời không mất real-time + phản hồi ngay trong chat.
    telegram_archive_dir: str = os.getenv("TELEGRAM_ARCHIVE_DIR", "/app/data/telegram")
    gdrive_archive_dir: str = os.getenv("GDRIVE_ARCHIVE_DIR", "/app/data/gdrive")
    s3_archive_dir: str = os.getenv("S3_ARCHIVE_DIR", "/app/data/s3")

    # --- Email Ingestion (IMAP IDLE, real-time — KHÔNG cron/poll định kỳ) ---
    email_enabled: bool = os.getenv("EMAIL_ENABLED", "false").lower() == "true"
    email_imap_host: str = os.getenv("EMAIL_IMAP_HOST", "imap.mail.yahoo.com")
    email_imap_port: int = int(os.getenv("EMAIL_IMAP_PORT", "993"))
    # Bắt buộc dùng App Password (KHÔNG dùng mật khẩu đăng nhập chính) — Yahoo/
    # Gmail đều yêu cầu App Password riêng cho IMAP bên thứ 3. Set trực tiếp
    # trong .env trên máy bạn, KHÔNG gõ qua chat/nơi khác.
    email_imap_username: str = os.getenv("EMAIL_IMAP_USERNAME", "")
    email_imap_app_password: str = os.getenv("EMAIL_IMAP_APP_PASSWORD", "")
    email_folder: str = os.getenv("EMAIL_FOLDER", "INBOX")
    # Lưu VĨNH VIỄN file đính kèm — sibling của INGEST_FOLDER, cùng lý do với
    # TELEGRAM_ARCHIVE_DIR ở trên (tránh file_watcher bắt lại, giữ real-time).
    email_archive_dir: str = os.getenv("EMAIL_ARCHIVE_DIR", "/app/data/email")
    # Chỉ nạp mail có chữ này trong TIÊU ĐỀ (không phân biệt hoa/thường) — bắt
    # buộc khi dùng hòm mail cá nhân (không phải hộp thư riêng cho doanh nghiệp)
    # để tránh nạp nhầm email đời thường. Mail không khớp bị bỏ qua HOÀN TOÀN
    # (không đọc, không đánh dấu \Seen) — không đụng gì tới hộp thư cá nhân.
    email_subject_marker: str = os.getenv("EMAIL_SUBJECT_MARKER", "INGEST")
    # Từ khóa PHỤ (đi sau marker ở trên) để ra lệnh XÓA thay vì nạp. Vd tiêu đề
    # "INGEST DELETE bao_cao.pdf" → xóa tài liệu 'bao_cao.pdf' khỏi Qdrant + đĩa.
    # So khớp không phân biệt hoa/thường, giống email_subject_marker.
    email_delete_keyword: str = os.getenv("EMAIL_DELETE_KEYWORD", "DELETE")
    # TTL cho việc coi 1 Message-ID là "đã xử lý" — chống trùng do SMTP retry
    # hoặc mail provider tự copy/forward thư vào lại INBOX (không phải app-side
    # bug — 2 UID khác nhau nhưng cùng Message-ID nghĩa là 2 mail vật lý thật).
    email_dedup_ttl_seconds: int = int(
        os.getenv("EMAIL_DEDUP_TTL_SECONDS", str(30 * 24 * 3600))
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

    # --- Streaming per-file (Kafka-native, thay Celery) ---
    # Topic mang 1 event = 1 file (xem schemas/streaming.py).
    kafka_topic_file_events: str = os.getenv(
        "KAFKA_TOPIC_FILE_EVENTS", "document-file-events"
    )
    kafka_topic_file_dlq: str = os.getenv("KAFKA_TOPIC_FILE_DLQ", "document-file-dlq")
    ingest_consumer_group: str = os.getenv("INGEST_CONSUMER_GROUP", "file-ingest-group")
    # Số lần retry tại chỗ trước khi đẩy 1 file lỗi sang DLQ.
    ingest_max_retries: int = int(os.getenv("INGEST_MAX_RETRIES", "3"))
    # Vòng lặp replay dài hạn (scheduler) cho file DLQ vì Qdrant sập — lịch
    # 3'/6'/12', tối đa 3 lần (xem app.services.dlq_replay). Bật mặc định vì
    # đây là lưới an toàn thuần túy, không có side-effect nếu không có gì để
    # replay.
    dlq_replay_enabled: bool = (
        os.getenv("DLQ_REPLAY_ENABLED", "true").lower() == "true"
    )
    # Micro-batch embedding: số chunk gom mỗi lần gọi Ollama /api/embed.
    embed_batch_size: int = int(os.getenv("EMBED_BATCH_SIZE", "64"))
    # Số file xử lý SONG SONG trong 1 worker (Option C). Nên khớp OLLAMA_NUM_PARALLEL
    # để không thừa/thiếu request lên Ollama. Cũng là max_records mỗi batch getmany.
    ingest_max_concurrency: int = int(os.getenv("INGEST_MAX_CONCURRENCY", "4"))
    # Ngưỡng Claim Check: payload lớn hơn thì ghi file tạm thay vì nhúng vào event.
    claim_check_threshold_bytes: int = int(
        os.getenv("CLAIM_CHECK_THRESHOLD_BYTES", str(512 * 1024))
    )
    # Watcher: thư mục theo dõi + debounce (giây) chống bắn event trùng khi ghi dở.
    watch_folder: str = os.getenv(
        "WATCH_FOLDER", os.getenv("INGEST_FOLDER", "/app/data/inbox")
    )
    watch_debounce_seconds: float = float(os.getenv("WATCH_DEBOUNCE_SECONDS", "2.0"))

    # --- Conversational RAG ---
    # rag_min_score đã khai báo ở mục Retrieval (default 0.65) — không lặp lại.
    multi_query_word_threshold: int = int(os.getenv("MULTI_QUERY_WORD_THRESHOLD", "10"))
    chat_session_ttl: int = int(os.getenv("CHAT_SESSION_TTL", "1800"))  # 30 minutes
    chat_max_turns: int = int(os.getenv("CHAT_MAX_TURNS", "10"))  # Keep 10 turns max
    chat_window_size: int = int(
        os.getenv("CHAT_WINDOW_SIZE", "5")
    )  # Use last 5 turns for LLM prompt

    # --- OpenAI-compatible API (cho Open WebUI / client OpenAI khác) ---
    # Bearer token bắt buộc cho /v1/*. Rỗng = endpoint từ chối MỌI request (an
    # toàn theo mặc định) — phải set tay trong .env trước khi dùng.
    openai_compat_api_key: str = os.getenv("OPENAI_COMPAT_API_KEY", "")
    # Danh sách origin được phép gọi API qua trình duyệt (CORS), phân tách bởi
    # dấu phẩy. Rỗng mặc định = không bật CORS cho origin nào — set khi có
    # frontend/widget browser-based cần gọi thẳng (Open WebUI tự nó KHÔNG cần
    # mục này vì gọi server-to-server, xem docstring routes/openai_compat.py).
    # rstrip("/") vì trình duyệt gửi header Origin KHÔNG có dấu / cuối — nếu
    # không strip, "https://x.com/" sẽ không khớp "https://x.com" và CORS bị
    # chặn âm thầm dù đã cấu hình đúng domain.
    cors_origins: tuple[str, ...] = tuple(
        o.strip().rstrip("/")
        for o in os.getenv("CORS_ORIGINS", "").split(",")
        if o.strip()
    )

    # --- Admin Authentication ---
    admin_password: str = os.getenv("ADMIN_PASSWORD", "admin")

    def __post_init__(self):
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError(
                f"chunk_overlap ({self.chunk_overlap}) must be "
                f"strictly less than chunk_size ({self.chunk_size})"
            )


settings = Settings()
