# Codebase Context & Deep Technical Dive: Document Ingestion Pipeline

This document provides a highly detailed, technical overview of the Document Ingestion Pipeline. It goes beyond the high-level architecture to explain *how* the system is implemented, highlighting crucial design patterns, code snippets, and edge cases to give Large Language Models (like Claude) a complete understanding of the codebase without needing to read every file.

## 1. High-Level Architecture
- **API (FastAPI):** Exposes REST endpoints (`/ingest/run`, `/ingest/preview`, `/jobs/{job_id}`, `/search`, `/rag/chat`).
- **Worker (Celery):** Handles heavy tasks (Parsing, OCR, Chunking, Embedding).
- **Redis:** Serves as the message broker for Celery AND a distributed state/lock manager.
- **Ollama:** Local LLM Server (GPU-accelerated) providing the `nomic-embed-text` embedding model and `llama3.2` for generation.
- **Qdrant:** Vector database storing `768`-dimensional vectors.

## 2. Crucial Design Patterns & Mechanisms

### A. Celery Fan-Out / Fan-In (Chord Pattern)
To handle a folder with multiple documents efficiently, the system uses Celery's `chord` primitive.
**File:** `src/app/tasks/ingest.py`
1. **Master Task (`ingest_task`):** Scans the `data/inbox/` folder using `FolderReader`. For each file, it spawns a subtask.
2. **Subtasks (`ingest_file_subtask`):** Each subtask takes one file, chunks it, embeds it, and upserts it to Qdrant.
3. **Callback (`finalize_ingest_job`):** Once ALL subtasks finish, Celery triggers this callback to aggregate the results and update the final job status in Redis.

*Crucial Snippet (Master Task Dispatch):*
```python
subtasks = []
for doc_file in files:
    file_dict = {"source": doc_file.source, "content": doc_file.content}
    subtasks.append(ingest_file_subtask.s(file_dict, job_id))

# Celery chord: Fan-out to subtasks, then Fan-in to callback
callback = finalize_ingest_job.s(job_id)
chord(subtasks)(callback)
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
### R. Event-Driven Ingestion Pipeline with Apache Kafka
**Files:** `src/app/clients/kafka_client.py`, `src/app/services/kafka_consumer.py`, `docker-compose.yml`, `docs/kafka_event_driven_ingestion.md`
- Implements an asynchronous Event-Driven Architecture (EDA) decoupling metadata event streams from heavy file ingestion workloads.
- **Kafka Service:** Integrated via Docker Compose in KRaft mode listening on `document-ingestion-events` topic.
- **Consumer Service:** `kafka_consumer.py` uses `aiokafka` to process metadata events asynchronously with At-Least-Once commit guarantees and Dead Letter Queue (`document-ingestion-dlq`) for unparseable payloads.

### S. Google Drive Automated Sync & Vector Reconciliation (Auto-Purge)
**Files:** `src/app/services/gdrive_service.py`, `src/app/tasks/gdrive_task.py`, `scripts/sync_gdrive.py`
- Implements automated synchronization with Google Drive via Service Account / OAuth credentials.
- **Reconciliation Engine:** Periodically checks local inbox against remote Google Drive file listings.
- **Automated Vector Purge:** When a document is deleted from Google Drive, the reconciliation task automatically deletes the local downloaded file AND purges all corresponding document vector points from Qdrant Vector DB, maintaining 100% data consistency.

## 3. Directory Layout Deep-Dive
- `src/app/api/`: FastAPI routes (`/ingest/run` triggers Celery; `/ingest/preview` runs `parser_service` synchronously; `/rag/stream` for SSE chat; `/eval` for RAG Triad).
- `src/app/core/`: Initializes Singletons (`job_store`, `celery_app`, `OllamaClient`, `HttpClientManager`, `KafkaClient`, config).
- `src/app/services/`: Pure Python business logic (Chunking, Parsing, Hybrid Retrieval, Rank Fusion, Sparse Encoding, Reranking, Memory, Evaluation, GDrive Sync, Kafka Consumer).
- `src/app/tasks/`: Celery task definitions (Ingest, Evaluation, GDrive Sync).
- `tests/`: Extensive pytest suite (178+ test cases covering async RAG, hybrid search, RRF, streaming, Kafka events, GDrive sync, and rerankers).
- `scripts/`: E2E async polling tests, streaming test (`test_streaming.py`), GDrive sync script (`sync_gdrive.py`), and environment bootstrapping.

## 4. Operational Summary
If you (Claude) need to debug or extend this system:
1. **Adding a new Reranker strategy:** Inherit from `BaseReranker` in `src/app/services/reranker.py` and register it in `RerankerFactory`.
2. **Switching Reranker at runtime:** Update `RERANKER_TYPE` in `.env` (`onnx` | `cohere` | `none`).
3. **Debugging Kafka Event Flow:** Inspect Kafka container logs (`docker compose logs kafka`) or check DLQ topic `document-ingestion-dlq`.
4. **Google Drive Sync Issues:** Check `gdrive_service.py` credentials, verify Service Account permissions, or run `python scripts/sync_gdrive.py` manually.
5. **Changing LLM/Vector size:** Update `.env` (`OLLAMA_EMBED_MODEL` and `VECTOR_SIZE`). Qdrant collection must be re-created if vector size changes.
6. **Debugging ingestion getting stuck:** Look into Redis (`redis-cli get lock:inbox` or `all_jobs`) and the Celery worker logs. The `FolderReader` or a specific file might be causing a silent hang if an exception isn't caught properly in the subtask.
