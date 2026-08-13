# Codebase Context & Deep Technical Dive: Document Ingestion Pipeline

This document provides a highly detailed, technical overview of the Document Ingestion Pipeline. It goes beyond the high-level architecture to explain *how* the system is implemented, highlighting crucial design patterns, code snippets, and edge cases to give Large Language Models (like Claude) a complete understanding of the codebase without needing to read every file.

## 1. High-Level Architecture
- **API (FastAPI):** Exposes REST endpoints (`/ingest/run`, `/ingest/event`, `/ingest/preview`, `/jobs/{job_id}`, `/search`, `/rag/chat`, `/rag/stream`, `/eval`, `/metrics/basic`).
- **⚠️ Celery đã bị GỠ BỎ HOÀN TOÀN (xem §R).** Không còn service `worker`/`beat`, không còn `tasks/ingest.py`/`tasks/gdrive_task.py`/`services/kafka_consumer.py` (đã xóa khỏi repo). Toàn bộ ingestion giờ chạy qua 3 tiến trình asyncio nhẹ, Kafka-native: `file-watcher`, `ingest-worker`, `scheduler`.
- **Redis:** Message broker cho Kafka producer retry state + distributed lock/job-state manager (`job_store`) + buffer RAG Triad eval + state tracking GDrive (`gdrive:seen`, `gdrive:in_flight:*`).
- **Kafka (KRaft mode):** Event bus per-file, topic chính `document-file-events` (1 event = 1 file, key = `doc_id` để giữ thứ tự created→modified→removed cho cùng file).
- **Ollama:** Local LLM Server (GPU-accelerated, `OLLAMA_NUM_PARALLEL=4`) cung cấp `nomic-embed-text` (embedding) và LLM sinh câu trả lời (mặc định `qwen2.5:3b-instruct`).
- **Qdrant:** Vector database, named vectors (`dense` 768 chiều + `bm25` sparse) cho Hybrid Search.

## 2. Crucial Design Patterns & Mechanisms

### A. Kafka-Native Per-File Streaming Ingestion (THAY THẾ Celery chord — đã xóa)
**Files:** `src/app/services/ingestion_dispatch.py`, `src/app/workers/ingest_worker.py`, `src/app/schemas/streaming.py`, `src/app/api/routes/ingest.py`

Kiến trúc cũ (Celery `chord`: `ingest_task` scan folder → fan-out `ingest_file_subtask` → fan-in `finalize_ingest_job`) đã bị **xóa hoàn toàn** khỏi repo (`tasks/ingest.py` không còn tồn tại). Thay bằng streaming per-file thuần Kafka:

1. **Dispatch (`ingestion_dispatch.start_batch_ingestion`):** `POST /ingest/run` enumerate `INGEST_FOLDER` (`FolderReader.list_sources()` — chỉ liệt kê path, KHÔNG đọc nội dung), tạo `job_id`, `set_docs_total`, rồi phát **1 `FileIngestEvent`/1 file** vào topic `document-file-events` (key = `doc_id` → cùng file luôn về cùng partition, giữ thứ tự).
2. **Consume (`IngestWorker.run_forever`):** `getmany()` kéo tối đa `INGEST_MAX_CONCURRENCY` message, xử lý **song song** qua `asyncio.Semaphore` + `gather`, gọi thẳng `process_document_file()` cho **RIÊNG 1 file** — RAM bounded, không nạp cả folder cùng lúc như bản Celery cũ.
3. **Fan-in thay `finalize_ingest_job`:** Không còn callback tập trung — mỗi worker tự `job_store.increment_and_maybe_finalize()` sau khi xử lý xong 1 file; job tự chuyển `succeeded` khi đủ `docs_total` (đếm phân tán, không cần đợi barrier).
4. **At-Least-Once + Commit-theo-batch:** Chỉ commit offset Kafka SAU KHI mọi file trong batch đã an toàn (upsert Qdrant xong hoặc đã đẩy DLQ). Nếu 1 file lỗi hạ tầng ngoài dự kiến → **không commit cả batch** → Kafka redeliver, idempotency (deterministic `point_id`) lo phần đã xong.
5. **Retry + DLQ:** Lỗi hạ tầng (Ollama/Qdrant) retry tại chỗ `INGEST_MAX_RETRIES` lần (backoff `2^attempt`); lỗi file hỏng (`ParserError`, `OSError`) **không retry**, đẩy thẳng `document-file-dlq`.
6. **Nguồn bất kỳ qua `POST /ingest/event`:** Endpoint generic nhận thẳng 1 `FileIngestEvent` (dùng cho S3/webhook/external hook sau này) — không cần biết trước nguồn là gì, chỉ cần tuân theo schema `FileIngestEvent`.

*Crucial Snippet (per-file dispatch, thay chord):*
```python
async def emit_file_events(sources: list[str], job_id: str) -> None:
    for source in sources:
        event = FileIngestEvent(doc_id=make_doc_id(source), source_path=source,
                                 change_type=ChangeType.CREATED, job_id=job_id)
        await kafka_producer.send_event(topic=settings.kafka_topic_file_events,
                                         value=event.to_kafka_value(), key=event.doc_id)
```

### B. Distributed Locking & Double-Dispatch Prevention
To prevent a user from calling `/ingest/run` multiple times while a job is already processing the folder, the system implements a strict locking mechanism via Redis.
**File:** `src/app/services/job_manager.py` & `src/app/core/job_store.py`
- The `JobManager` enforces a one-way state machine: `QUEUED -> RUNNING -> SUCCEEDED | FAILED`.
- When an ingestion starts, a Redis key is set representing the lock on the `data/inbox` folder.
- If another request comes in, the system returns `HTTP 409 Conflict`.
- In the `finalize_ingest_job` callback, `job_store.release_folder_lock()` is strictly called to free the folder, even on failure.

### C. Smart Parser, Unicode Normalization & OCR Fallback
**File:** `src/app/services/parser_service.py`
The system attempts to read documents via text-layers first (fastest) and automatically falls back to OCR if the document is a scanned image.
1. **Vietnamese NLP Optimization (Unicode Normalization):** All extracted text is normalized using `unicodedata.normalize("NFC", text)`. This prevents Unicode search issues (especially with Vietnamese combining characters vs. precomposed characters), greatly increasing vector search accuracy.
2. **PDF Fallback Logic:**
   - It tries to extract text using `pypdf`.
   - If the returned text is completely empty (indicating a scanned PDF without a text layer) AND `settings.ocr_enabled` is true, it routes the file to `ocr_service.ocr_pdf(path)`.
3. **Error Handling:** If a file is completely unreadable/corrupt, it raises a `ParserError`. The Master Task catches this, skips the file, logs a warning, and continues processing the rest. It does NOT crash the entire batch.

*Crucial Snippet (Parser Fallback):*
```python
def parse_pdf(path: str | Path) -> list[str]:
    try:
        reader = PdfReader(str(path))
        pages = [_normalize(page.extract_text() or "") for page in reader.pages]
    except PdfReadError as exc:
        raise ParserError(f"Không đọc được PDF '{path.name}': {exc}") from exc

    blocks = [p for p in pages if p]
    if not blocks:
        if settings.ocr_enabled:
            # Fallback to OCR if no text layer is found
            return ocr_service.ocr_pdf(path)
        return []
    return blocks
```

### D. Missing Result Detection (Deduplication)
In distributed systems, callbacks can sometimes receive duplicated results or miss results if a worker hard-crashes.
**File:** `src/app/tasks/ingest.py` -> `finalize_ingest_job`
- The callback deduplicates incoming results using a dictionary: `deduped_results = {r["file"]: r for r in results}` (Last-write-wins).
- It compares `len(deduped_results)` against `docs_total` stored previously in Redis.
- If results are missing, it safely marks the job as `failed` with a "Missing results" error instead of falsely reporting success.

### E. UI-Ready Chunking Strategy
**File:** `src/app/services/chunking_service.py`
- Uses LangChain's `RecursiveCharacterTextSplitter`.
- **Default settings:** `CHUNK_SIZE = 1000` characters, `CHUNK_OVERLAP = 150`. Tích hợp Text Normalization trước khi chia chunk để dọn rác văn bản.
- **UI-Ready:** It automatically tracks the exact coordinates (`char_start` and `char_end`) for each chunk. When the backend returns query results, the frontend UI can use these coordinates to accurately highlight (yellow mark) the matched text in the original document view.

### F. Embedding and Qdrant Upsert (Deterministic IDs)
- In `ingest_file_subtask`, Ollama generates a `768`-dimensional vector per chunk using `nomic-embed-text`.
- Vectors are pushed to Qdrant using a batch upsert (`worker_qdrant_client.upsert(points)`).
- The Qdrant Point ID is generated deterministically: `make_point_id(source, chunk.index)` (an MD5 hash of filename + index) to avoid duplicating data if the same file is re-ingested.

### G. Asynchronous API Flow & Auto-Polling (E2E Testing)
**File:** `scripts/test_e2e_async.sh` & `src/app/api/routes/ingest.py`
Because ingestion relies on heavy LLM computations via Ollama, the API avoids synchronous timeouts by using an asynchronous flow:
- `POST /ingest/run` triggers the Celery job and immediately returns `{"job_id": "...", "status": "queued"}`.
- The client must poll `GET /jobs/{job_id}` to check the actual status and get the final `docs_processed` and `docs_failed` counts.
- **E2E Automation:** A bash script (`scripts/test_e2e_async.sh`) is implemented to automate this entire flow. It automatically extracts the `job_id`, implements a while-loop to poll the `/jobs` endpoint every 2 seconds, parses the JSON status, and outputs a satisfying `[PASS]` / `[FAIL]` trace to the terminal.

### H. Immutable Retry Mechanism & Fault Tolerance
**File:** `src/app/api/routes/jobs.py` & `scripts/test_retry.sh`
- If an external dependency like Ollama or Qdrant fails, the worker gracefully catches the exception, marks the specific file as `failed`, updates the job store, and releases the folder lock to prevent deadlocking.
- The system exposes a `POST /jobs/{failed_job_id}/retry` endpoint. It extracts only the files that failed in the original job and spawns a new Celery task.
- **Immutable Logs:** The retried job receives a new ID (`retry-<original_uuid>`). The original failed job's history and traceback remain intact in the database for auditing and SRE troubleshooting.

### I. Identity-Based Deduplication
**File:** `src/app/services/ingest_pipeline.py` & `src/app/services/reader_service.py`
- Before a file is chunked and embedded (which is extremely expensive), the system calculates an identity hash based on file properties (filename, size, modification time).
- It queries Qdrant to check if vectors for this file already exist.
- If they exist AND the `content_hash` matches, it skips processing (`action: skipped_duplicate`), saving massive GPU/CPU resources.

### J. Real-time Monitoring with Celery Flower & Custom UI
**File:** `docker-compose.yml` & `src/app/core/celery_app.py`
- The pipeline uses Celery Flower for real-time task monitoring.
- **Configuration:** Celery is configured with `worker_send_task_events=True`, `task_send_sent_event=True`, and `task_track_started=True` to provide fine-grained, real-time status updates in Flower.
- **Custom UI:** Flower's standard UI is overhauled using `--inspect-css` to inject modern, dark-mode CSS directly via Docker volumes without altering Flower's core code.

### K. Conversational RAG & Multi-Query Architecture
**Files:** `src/app/api/routes/chat.py`, `src/app/services/rag_service.py`, `src/app/services/multi_query_service.py`, `src/app/services/memory_service.py`, `src/app/core/ollama_client.py`
To support intelligent AI chat functionality (`POST /rag/chat`), the system uses a highly resilient 3-pillar design:
1. **Multi-Query Retrieval:** `MultiQueryService` rewrites complex queries into sub-queries.
   - **NFC Deduplication:** Normalizes sub-queries to Unicode NFC to strip out semantically identical variations before querying.
   - **Isolated Concurrency:** Uses `ThreadPoolExecutor` to query Qdrant in parallel. Individual thread failures (e.g., network timeouts) are caught per-future and do not crash the main thread.
2. **Context Memory (Sliding Window):** `MemoryService` stores history in Redis with atomic Pipeline operations and a strict 30-minute TTL.
   - **Singleton Pool:** Implements a strict Singleton Redis connection pool, preventing connection exhaustion attacks.
   - **Leakage Prevention:** Ignores storing sessions if `session_id` is None, and explicitly drops system error responses (via `is_error=True` flags).
3. **RAG Orchestration & Guardrails:** `RAGService` acts as the orchestrator.
   - **Dynamic Context Budget:** Measures history length (up to 800 chars) and allocates the massive remaining budget to document chunks.
   - **RAG Confidence Guardrail:** Enforces `RAG_MIN_SCORE`. If Qdrant returns chunks with scores below this threshold, the pipeline short-circuits to "Tôi không tìm thấy thông tin" and completely skips LLM generation. This drastically cuts LLM hallucination and saves massive compute tokens.
   - **Centralized HTTP Resilience:** All LLM interactions (embedding and generating) are routed through the new `OllamaClient` singleton. This eliminates `urllib` blocking issues, implements HTTPX connection pooling, and features a robust Exponential Backoff retry mechanism to survive 429/502/503 errors and timeouts gracefully.
   - **Non-blocking API:** The `/rag/chat` route is designed as a synchronous `def` route, running in Starlette's threadpool to prevent `time.sleep` or `.result()` calls from blocking the main FastAPI event loop.

### L. Distributed Tracing & Log Context UUID
**Files:** `src/app/core/celery_app.py`
In a highly concurrent Celery worker environment, debugging specific jobs is difficult without Correlation IDs. The system implements a robust context-tracking mechanism:
1. **ContextVars Injection:** A `contextvars.ContextVar("job_id")` is utilized in tandem with `logging.setLogRecordFactory` to prepend `[job_id: <UUID>]` to every log emitted by the worker (including Celery's native tracing logs).
2. **Signal-based Extraction:** Hooks into Celery's `@task_prerun` signal. Crucially, it leverages `inspect.signature` to accurately bind and extract the `job_id` from either positional `args` or keyword `kwargs`. It also includes a **`bind=True` defense mechanism** that automatically strips the `self` parameter from the signature before binding, preventing argument-shifting bugs where `job_id` accidentally assumes the value of an adjacent argument.
3. **Anti-Leakage Cleanup:** Hooks into `@task_postrun` to explicitly reset the context variable, strictly preventing UUID leakage (Log Pollution) between tasks due to Celery's worker-process reuse.

### M. Batch Embedding Optimization
**Files:** `src/app/services/embedding_service.py` & `src/app/services/ingest_pipeline.py`
- Replaces individual chunk embedding HTTP loops with batch embedding via Ollama's `/api/embed` endpoint.
- Ingestion chunks are grouped into batches of 100. This eliminates single-chunk HTTP round-trip overhead, accelerating document ingestion throughput by orders of magnitude.

### N. Real-time Streaming Response (Server-Sent Events)
**Files:** `src/app/core/ollama_client.py`, `src/app/services/rag_service.py`, `src/app/api/routes/chat.py`
- Exposes `POST /rag/stream` returning a FastAPI `StreamingResponse` using SSE (`text/event-stream`).
- `OllamaClient.stream_generate()` consumes line-delimited NDJSON chunks from Ollama via `httpx` streaming.
- `RagService.ask_stream()` yields SSE frames (`data: {"content": "...", "is_final": false}\n\n`), calculates total token usage/latency on final chunk, and atomically saves the turn to `MemoryService`.

### O. Advanced Hybrid Search (Dense + BM25 Sparse Vector + RRF Fusion)
**Files:** `src/app/services/sparse_encoder.py`, `src/app/services/rank_fusion.py`, `src/app/services/retriever.py`, `src/app/clients/qdrant_client.py`
- Implements hybrid retrieval combining Dense vector search (`nomic-embed-text`) with Sparse keyword search (BM25 via `FastEmbed`).
- Qdrant collection stores named vectors: dense vector + `text-sparse` vector.
- `rank_fusion.py` implements Reciprocal Rank Fusion (RRF: $RRF(d) = \sum \frac{1}{k + r_i}$) on Python app-level to merge dense and sparse rankings seamlessly.
- Preserves raw Cosine score on the dense branch to ensure RAG Confidence Guardrail (`max_score >= RAG_MIN_SCORE`) functions accurately without rank-distortion hallucination.

### P. Pluggable Reranker Architecture (Strategy & Factory Pattern)
**Files:** `src/app/services/reranker.py`, `src/app/core/config.py`
- Implements a flexible Strategy Pattern for post-retrieval reranking configured via `.env` (`RERANKER_TYPE`).
- **Strategies Supported:**
  - `ONNXReranker` (Default Local): Uses `onnxruntime` + quantized `bge-reranker-base.onnx` (< 200MB RAM, CPU-optimized, sub-300ms latency).
  - `CohereReranker` (Cloud SaaS): Uses official `cohere` Python SDK (`ClientV2`) for zero local RAM usage and state-of-the-art accuracy.
  - `NullReranker` (Pass-through): Returns raw Hybrid RRF ordering when `RERANKER_TYPE=none`.
- **Graceful Fallback:** `RerankerFactory` automatically falls back to `NullReranker` if network or API errors occur, preventing service outages.

### Q. One-Command Bootstrapper & Celery Beat Liveness Healthcheck
**Files:** `Makefile`, `run_project.sh`, `docker-compose.yml`
- Provides an enterprise-grade `Makefile` with targets (`make up`, `make check`, `make models`, `make ingest`, `make wait-health`, `make test`, `make clean`).
- `run_project.sh` provides a single-command wrapper executing `make up` for users unfamiliar with `make`.
- Automatically checks environment (WSL2, Docker daemon, memory), launches the stack (`docker compose up -d`), waits for `/ready`, verifies and pulls required Ollama models (`llama3.2` & `nomic-embed-text`), and triggers initial document ingestion.
### R. Local Real-time Watcher (inotify) — "đồng hồ" chung cho MỌI nguồn ghi vào đĩa
**File:** `src/app/workers/file_watcher.py`

Container riêng (`file-watcher`), dùng thư viện `watchdog` (inotify trên đĩa thật — KHÔNG dùng FUSE vì FUSE không đáng tin cho inotify). Cơ chế:
1. **Theo dõi `WATCH_FOLDER`** (mặc định = `INGEST_FOLDER`), bắt `on_closed`/`on_moved`/`on_deleted` — `on_closed` (`IN_CLOSE_WRITE`) là tín hiệu "file ghi xong" đáng tin nhất, tránh đọc file đang ghi dở.
2. **Debounce (`WATCH_DEBOUNCE_SECONDS`, mặc định 2s):** gom nhiều event của cùng 1 path (rclone hay ghi partial/rename nhiều lần) rồi mới phát 1 `FileIngestEvent` duy nhất.
3. **Quét bù lúc khởi động (`_startup_rescan`):** emit `CREATED` cho mọi file có sẵn khi watcher vừa start — không bỏ sót file xuất hiện lúc watcher chưa kịp chạy. Idempotency (content_hash dedup) ở `process_document_file` lo phần không đổi.
4. **Ý nghĩa kiến trúc quan trọng:** watcher này **không quan tâm file tới từ đâu** — local upload, `rclone sync` (Drive), hay bất kỳ tool nào ghi file vào `data/inbox` đều được bắt **near-real-time** (độ trễ ≈ debounce, vài giây) qua CÙNG 1 đường. Đây là lý do local upload thấy log gần như tức thì: người dùng ghi file → inotify bắt trong ~2s → Kafka event → `ingest-worker` xử lý ngay.

### R2. Scheduler (thay Celery Beat) — "đồng hồ" đẩy nguồn cloud vào watcher ở trên
**File:** `src/app/workers/scheduler.py`

Vòng lặp `asyncio` nhẹ, KHÔNG phụ thuộc Celery broker, gánh 2 việc định kỳ Beat từng làm — xem chi tiết cơ chế GDrive ở §S.

### S. Google Drive Sync — 2 chế độ, chọn qua `GDRIVE_STREAM_MODE`
**Files:** `src/app/services/gdrive_service.py` (mirror mode), `src/app/services/gdrive_change_detector.py` (stream mode), `src/app/workers/scheduler.py`, `config/rclone.conf`

Đã bỏ Google API client Python (`google-api-python-client`) trong đường sync chính, chuyển sang **rclone** (binary CLI, remote `gdrive` khai báo trong `config/rclone.conf` bằng Service Account JSON, scope `drive.readonly`). Có **2 chế độ**, đánh đổi khác nhau:

**Chế độ mặc định — Mirror (`GDRIVE_STREAM_MODE=false`):**
- `GoogleDriveSyncService.sync_folder()` chạy `rclone sync` — **tải toàn bộ nội dung** file mới/đổi về `data/inbox/gdrive/`, rồi `_reconcile_deletions()` xóa file local + purge vector Qdrant cho file đã mất trên Drive.
- Chu kỳ: `GDRIVE_SYNC_INTERVAL_SECONDS` (ưu tiên, near-real-time nếu set thấp) hoặc `GDRIVE_SYNC_INTERVAL_MINUTES` (fallback, mặc định 30 phút — **đây chính là độ trễ "rclone thấy lâu"** nếu để mặc định).
- File hạ cánh vào `data/inbox/gdrive/` → **`file-watcher` (§R) tự bắt được** trong ~2s (debounce) vì nó theo dõi đúng thư mục này → Kafka event → ingest ngay. Vậy độ trễ tổng = `GDRIVE_SYNC_INTERVAL_*` (chờ tới lượt rclone sync) + ~2s debounce, KHÔNG phải "không có watcher cho cloud" — mà là "rclone sync đóng vai trò watcher gián tiếp, chu kỳ dài hơn watcher local".
- Nhược điểm: `rclone sync` **mirror toàn bộ folder** — corpus lớn thì tải lại thừa (dù không đổi nội dung, vẫn phải liệt kê+so sánh cả cây), tốn băng thông + I/O đĩa.

**Chế độ Stream (`GDRIVE_STREAM_MODE=true`) — "đồng bộ thông minh" bạn hỏi:**
**File:** `src/app/services/gdrive_change_detector.py`
- **KHÔNG mirror, KHÔNG tải nội dung lúc detect.** Mỗi chu kỳ chỉ chạy `rclone lsjson -R --hash` — lấy **metadata thôi** (path, size, modtime, md5Checksum do chính Google Drive trả sẵn, không phải rclone tự tính) → cực nhẹ, nhanh hơn mirror-sync nhiều lần vì không đụng nội dung file.
- **Diff bằng Redis state (`gdrive:seen` hash):** so `{rel_path: md5_hoặc_modtime+size}` hiện tại với lần trước → ra chính xác file nào CREATED/MODIFIED (hash đổi), file nào REMOVED (biến mất khỏi listing).
- **Self-healing:** còn đối chiếu chéo với Qdrant (`get_all_sources(prefix="gdrive/")`) — nếu 1 file có trên Drive, hash KHÔNG đổi, nhưng lại **thiếu vector trong Qdrant** (vd lần trước ingest lỗi) → vẫn coi là "changed", tự sửa mà không cần người can thiệp.
- **Emit-then-mark (an toàn khi crash):** phát Kafka event **TRƯỚC** (`send_and_wait` = chờ ack bền), rồi MỚI ghi state vào Redis. Crash giữa chừng → state chưa cập nhật → vòng poll sau tự phát lại → không mất file, chỉ trùng lặp vô hại (idempotency lo).
- **Cờ `in_flight` (Redis, TTL 1h):** đánh dấu file đang được worker xử lý, tránh detector phát trùng event khi 1 file đang dở dang giữa 2 vòng poll.
- **`ingest-worker` là bên tải bytes thật sự** (`_handle_remote()`): nhận event có `remote_ref` (vd `"gdrive:sub/a.pdf"`) → `rclone copyto` tải **1 file duy nhất** về thư mục tạm `GDRIVE_TEMP_DIR/<doc_id>/` → đọc → chunk/embed/upsert → **luôn xóa temp** (kể cả khi lỗi, `finally: shutil.rmtree`). Đĩa đỉnh ≈ (số file xử lý song song × file lớn nhất), không phụ thuộc tổng dung lượng corpus trên Drive.
- **Vì sao nhanh hơn rclone sync mirror:** vì mỗi chu kỳ chỉ liệt kê metadata (rẻ) thay vì tải+so nội dung, nên `GDRIVE_SYNC_INTERVAL_SECONDS` có thể để rất thấp (vd 10-20s) mà không tốn băng thông — đây là câu trả lời cho "rclone thì lâu": **lâu là do dùng mirror-sync, không phải do bản chất rclone chậm.** Stream mode dùng rclone chỉ để lsjson (rẻ) + copyto từng file khi thật sự cần (chỉ file thay đổi).

### U. Open WebUI Integration — Giao diện Chat Chính Thức
**Files:** `docker-compose.ui.yml`, `src/app/api/routes/openai_compat.py`

Open WebUI **không phải component ngoài lề** mà là giao diện chat chính thức của hệ thống, được tích hợp bài bản:

1. **Triển khai qua `docker-compose.ui.yml` riêng (Phương án B — tách biệt hoàn toàn):** Container `ghcr.io/open-webui/open-webui:main` chạy trên cổng `:3000`. Thiết kế KHÔNG join network của stack chính — gọi RAG API qua cổng `8000` đã publish ra host (`host.docker.internal:8000/v1`), y hệt cách một server ngoài gọi vào. Chạy bằng `make ui-up` / dừng `make ui-down`.

2. **Adapter tùy chỉnh sâu (`openai_compat.py`, 463 dòng):** Không dùng generic OpenAI proxy — file này được viết đặc biệt cho Open WebUI:
   - **Hai model tùy chỉnh:** `alex-dang-pro` (Multi-Query RAG, temperature=0.3, bám tài liệu chặt) và `alex-dang-flash` (single-pass RAG, nhanh hơn). Open WebUI hiển thị 2 model này trong menu chọn Model.
   - **Citation badge:** `_to_openwebui_sources()` convert `sources` của `RagService` sang đúng shape `{source, document, metadata, distances}` mà Open WebUI render thành badge nguồn bấm-xem-được bên dưới câu trả lời.
   - **Multimodal safe:** `_content_to_text()` xử lý content dạng list (chuẩn multimodal OpenAI khi kèm ảnh/file) — Open WebUI gửi định dạng này, không phải lúc nào cũng là `str`.
   - **Token budget guard:** `_split_question_and_history()` cắt history theo `chat_window_size`, tránh Open WebUI đẩy toàn bộ lịch sử dài vào một request → không còn ngân sách cho RAG chunks.
   - **Auth:** Bearer token (`OPENAI_COMPAT_API_KEY`). Rỗng trong `.env` = từ chối MỌI request (an toàn theo mặc định). `/rag/chat` hiện không có auth — endpoint compat này lộ diện rộng hơn nên bắt buộc xác thực.

3. **Upload file kéo-thả từ Open WebUI:** Volume bind-mount `./data/inbox/openwebui:/app/backend/data/uploads` — file người dùng kéo-thả vào khung chat Open WebUI hạ cánh thẳng vào `data/inbox/openwebui/`, `file-watcher` (§R) bắt qua inotify trong ~2s, ingest vào Qdrant ngay. Không cần bất kỳ webhook hay xử lý thêm.

4. **`/v1/files` endpoint:** Cho phép client gọi API thủ công upload file theo chuẩn OpenAI. Lưu file vào `data/inbox/manual/` rồi gọi `start_batch_ingestion()` ngay lập tức.

**Tóm lại:** `openai_compat.py` là cầu nối được viết chuyên biệt để hệ thống Hybrid RAG xuất hiện như một AI model trong Open WebUI — không phải tích hợp chung chung mà là customized từ model ID, citation shape, đến token budget.

### T. Google Drive Push Notifications — real-time thật (thay poll khi bật)
**Files:** `src/app/services/gdrive_watch_service.py`, `src/app/api/routes/webhooks.py`, `src/app/workers/scheduler.py` (`_gdrive_watch_loop`), docker-compose `cloudflared`

Cả 2 chế độ ở §S đều là **poll** (chủ động hỏi lại định kỳ) — độ trễ tối thiểu = 1 chu kỳ poll. Đây là cơ chế **push thật**: Google tự gọi vào server của ta ngay khi có thay đổi, dùng Drive API `changes.watch()` (KHÔNG phải rclone — rclone không hỗ trợ webhook, phần này gọi thẳng `googleapiclient.discovery.build("drive","v3",...)`).

1. **Đăng ký kênh (`GDriveWatchService.register_channel`):** lấy `startPageToken` (điểm mốc bắt đầu theo dõi thay đổi), gọi `changes().watch(body={"id","type":"web_hook","address","token"})` — `address` là URL public (qua Cloudflare Tunnel) trỏ tới `POST /webhooks/gdrive`, `token` là secret tự sinh để verify request thật từ Google. Lưu channel info + `startPageToken` vào Redis.
2. **Nhận thông báo (`POST /webhooks/gdrive`):** Google gửi request **chỉ có header, không có body** (`X-Goog-Channel-Token`, `X-Goog-Resource-State`). Verify token khớp kênh đã đăng ký; `state="sync"` (ping xác nhận lúc vừa đăng ký) → chỉ ACK 200, không xử lý gì; các state khác → `BackgroundTasks.add_task()` xử lý NGẦM rồi trả 200 ngay (Google cần ACK nhanh, trả chậm/lỗi lặp lại sẽ bị backoff/hủy kênh).
3. **Lấy diff thật (`process_notification`):** gọi `changes().list(pageToken=...)` — trả đúng những gì đổi kể từ lần trước (không phải liệt kê lại toàn bộ như lsjson). Lọc theo phạm vi folder bằng `folder_index` (map folder_id → rel_path, dựng 1 lần lúc đăng ký kênh bằng duyệt đệ quy folder con, refresh mỗi lần gia hạn).
4. **Tái dùng state machine an toàn của §S:** mỗi thay đổi được giao lại cho `GDriveChangeDetector.emit_changed`/`emit_removed` — CÙNG 1 Redis state `gdrive:seen`/`in_flight` với đường poll, nên push và poll không bao giờ xử lý trùng/đá nhau.
5. **Poll cũ vẫn chạy song song làm lưới an toàn** (chu kỳ chậm hơn, theo `GDRIVE_SYNC_INTERVAL_*` hiện có) — phòng khi webhook bị lỡ (tunnel rớt, mạng gián đoạn).
6. **Gia hạn kênh:** Google giới hạn thời gian sống của kênh, `scheduler._gdrive_watch_loop` tự `renew_channel()` (hủy kênh cũ + đăng ký mới) mỗi `GDRIVE_CHANNEL_RENEW_HOURS` (mặc định 12h).
7. **Bề mặt public bị GIỚI HẠN CHỦ Ý:** Cloudflare Tunnel KHÔNG trỏ vào `api` (đầy đủ `/rag/chat`, `/ingest/run`, `/search`...) mà trỏ vào **`webhook_receiver.py`** — 1 ASGI app riêng, tối giản, chỉ có `POST /webhooks/gdrive` (đã verify token) + `GET /healthz`, tắt hẳn `/docs`/`/openapi.json`. Tunnel forward TOÀN BỘ path tới container đích nên nếu trỏ vào `api` thì mọi route không-xác-thực sẽ lộ ra Internet — tách app là cách chặn đúng gốc, đã verify sống: `curl <tunnel-url>/docs` → 404.
8. **URL tunnel tự động hoàn toàn — KHÔNG cần dán tay:** `tunnel_registrar.py` (worker riêng) poll endpoint metrics nội bộ của cloudflared (`GET http://cloudflared:20241/quicktunnel` → `{"hostname": "..."}`, đã verify sống bằng cloudflared thật) mỗi `TUNNEL_REGISTRAR_POLL_SECONDS` (mặc định 10s). Khi URL đổi (mỗi lần `cloudflared` restart) → ghi Redis `gdrive:watch:base_url` + `PUBLISH gdrive:webhook_url_changed`. `scheduler._gdrive_watch_loop` chạy song song 1 pubsub listener, nhận tin là `renew_channel()` NGAY — không chờ hết chu kỳ gia hạn 12h. `GDriveWatchService._resolve_base_url()` ưu tiên đọc URL này từ Redis, fallback `.env` (`GDRIVE_WEBHOOK_BASE_URL`) nếu dùng named tunnel/domain cố định (không cần registrar). Lệnh: `make gdrive-tunnel-up` (bật cả cụm) / `make gdrive-tunnel-url` (xem URL hiện tại, chỉ để debug — không cần dán vào đâu).
9. **Phạm vi cố ý KHÔNG làm:** xóa file local KHÔNG đồng bộ ngược lên Drive thật (quyết định giữ Service Account ở quyền `drive.readonly`, tránh rủi ro xóa nhầm dữ liệu chung trên Drive của mentor). Vẫn 1 chiều Drive → Local như §S.
10. **BẪY CẤU HÌNH (đã gặp thật, ghi lại để không lặp):** `docker-compose env_file` **KHÔNG** strip inline comment khi vế phải **RỖNG** — dòng `GDRIVE_WEBHOOK_TOKEN=   # ghi chú` làm giá trị biến trở thành đúng chuỗi `"# ghi chú"`. Đã gây: token webhook = dòng comment (verify vẫn "khớp" vì cả 2 phía cùng giá trị rác nên bug ẩn rất lâu), và `COHERE_API_KEY` = comment — chính là lý do `reranker.py` có workaround `key.startswith("#")`. Nguy hiểm nhất là `GDRIVE_WEBHOOK_BASE_URL` (nếu Redis trống sẽ fallback về chuỗi rác làm address webhook). **Quy tắc: biến có giá trị RỖNG thì viết comment ở dòng riêng phía trên.** Dòng có giá trị (`TOP_K=5  # ghi chú`) thì strip đúng, không sao.
11. **BẪY LOGGING:** `uvicorn` không cấu hình logger của app → thiếu `logging.basicConfig()` thì Python dùng "last resort handler" chỉ in **WARNING trở lên**, **nuốt sạch log INFO** — mất đúng dòng `"nhận notification"` cần nhất khi theo dõi real-time (triệu chứng: thấy `POST /webhooks/gdrive 200 OK` của uvicorn nhưng không có dòng log nghiệp vụ nào). `webhook_receiver.py` đã gọi `basicConfig(level=INFO)`.
12. **credentials Drive dùng RIÊNG, không qua rclone:** `changes.watch()`/`changes.list()` là REST API thật, rclone không hỗ trợ webhook nên không tái dùng được đường credentials của `gdrive_service.py` (đã refactor thuần rclone subprocess, không còn `service_account` Python nữa) — `GDriveWatchService._load_credentials()` tự nạp file JSON độc lập, có phân biệt rõ lỗi "path là thư mục" (dấu hiệu Docker tự tạo do bind-mount file chưa tồn tại — đã gặp thật trên máy dev) với lỗi khác.

## 3. Directory Layout Deep-Dive
- `src/app/api/`: FastAPI routes (`/ingest/run` phát per-file Kafka event; `/ingest/event` nhận event trực tiếp từ nguồn ngoài; `/ingest/preview` chạy `parser_service` đồng bộ; `/rag/stream` SSE chat; `/eval` RAG Triad; `/metrics/basic`).
- `src/app/workers/`: **3 tiến trình đứng độc lập (KHÔNG phải Celery)** — mỗi cái là 1 container riêng, entrypoint `python -m app.workers.<tên>`:
  - `file_watcher.py`: inotify local, near-real-time cho MỌI file hạ cánh vào `data/inbox` (xem §R).
  - `ingest_worker.py`: consumer Kafka `document-file-events`, xử lý per-file (xem §A).
  - `scheduler.py`: vòng lặp định kỳ — rclone sync/detect GDrive (§S) + đăng ký/gia hạn kênh push (§T) + RAG Triad eval sampled.
  - `webhook_receiver.py`: ASGI app tối giản CHỈ có `/webhooks/gdrive` — bề mặt duy nhất lộ ra Internet qua tunnel (§T).
  - `tunnel_registrar.py`: tự dò URL Cloudflare Quick Tunnel → Redis + pubsub, bỏ hẳn thao tác dán tay (§T).
- `src/app/core/`: Singletons (`job_store`, `OllamaClient`, `HttpClientManager`, `KafkaProducerClient`, config). **`celery_app.py` không còn tồn tại.**
- `src/app/services/`: Business logic thuần Python (Chunking, Parsing, Hybrid Retrieval, Rank Fusion, Sparse Encoding, Reranking, Memory, Evaluation, `gdrive_service.py` mirror mode, `gdrive_change_detector.py` stream mode, `gdrive_watch_service.py` push notification real-time, `ingestion_dispatch.py`).
- `src/app/api/routes/webhooks.py`: `POST /webhooks/gdrive` — nhận push notification từ Google (xem §T).
- `src/app/schemas/streaming.py`: `FileIngestEvent`/`ChangeType` — schema chung cho MỌI nguồn (local/GDrive/tương lai S3), không phân biệt nguồn ở tầng schema.
- `src/app/tasks/`: **CHỈ còn `evaluation.py`** (RAG Triad, gọi từ scheduler qua `run_evaluation_cycle` trực tiếp, không qua Celery). `ingest.py`/`gdrive_task.py` đã bị xóa.
- `tests/`: pytest suite **≥217 test cases** (54 file, đo bằng `pytest --collect-only`: 217 collected, 20 collection errors do thiếu credentials môi trường khi chạy ngoài container → số thật ≥237). Bao gồm: `test_gdrive_service.py` (mirror mode), `test_gdrive_change_detector.py` (stream mode, lsjson-diff + self-healing), `test_gdrive_watch_service.py` (push notification, channel lifecycle, folder scope filter), `test_webhooks_gdrive.py` (route xác thực token + ACK), `test_kafka.py`, `test_email_watch_service.py`, `test_s3_watch_service.py`, `test_telegram_watch_service.py`, `test_ingest_worker_{email,s3,telegram}.py`, `test_openai_compat.py`, `test_citations.py`, `test_semantic_cache.py`, `test_structured_logging.py`, `test_dlq_replay.py`, `test_heading_service.py`, `test_system_health.py`, stress test harness...
- `scripts/`: E2E polling tests, streaming test.

## 4. Operational Summary
If you (Claude) need to debug or extend this system:
1. **Adding a new Reranker strategy:** Inherit from `BaseReranker` in `src/app/services/reranker.py` và đăng ký trong `RerankerFactory`.
2. **Switching Reranker at runtime:** Đổi `RERANKER_TYPE` trong `.env` (`onnx` | `cohere` | `none`).
3. **Debug luồng ingest per-file:** Xem log `docker compose logs file-watcher ingest-worker scheduler`; kiểm tra DLQ topic `document-file-dlq`; `GET /jobs/{job_id}` xem per-file status qua `job_store.get_job_files()`.
4. **GDrive sync chậm/không thấy file mới:** Kiểm tra `GDRIVE_STREAM_MODE` (`true` = nhanh, chỉ lsjson-diff; `false` = mirror, chậm hơn theo `GDRIVE_SYNC_INTERVAL_MINUTES`). Xem log `scheduler` container. Reset state cưỡng bức: `GDriveChangeDetector().reset_seen_state()`.
5. **Thêm 1 nguồn mới (S3, webhook...):** KHÔNG cần sửa `ingest_worker.py`/schema — chỉ cần 1 producer mới (giống `GDriveChangeDetector`) tự phát `FileIngestEvent` vào `document-file-events` (trực tiếp hoặc qua `POST /ingest/event`). Nếu nguồn cần tải-tạm (không mirror), set `remote_ref` và thêm nhánh tải trong `IngestWorker._handle_remote()`.
6. **Changing LLM/Vector size:** Update `.env` (`OLLAMA_EMBED_MODEL`/`OLLAMA_LLM_MODEL` và `VECTOR_SIZE`). Qdrant collection phải tạo lại nếu đổi vector size.
7. **Debug ingestion bị treo:** Redis (`job_store` keys), log `ingest-worker` — không còn Celery worker để soi nữa, mọi lỗi giờ nằm trong 3 worker container ở trên.
