# Codebase Context & Deep Technical Dive: Document Ingestion Pipeline

This document provides a highly detailed, technical overview of the Document Ingestion Pipeline. It goes beyond the high-level architecture to explain *how* the system is implemented, highlighting crucial design patterns, code snippets, and edge cases to give Large Language Models (like Claude) a complete understanding of the codebase without needing to read every file.

## 1. High-Level Architecture
- **API (FastAPI):** Exposes REST endpoints (`/ingest/run`, `/ingest/event`, `/ingest/preview`, `/jobs/{job_id}`, `/search`, `/rag/chat`, `/rag/stream`, `/eval`, `/metrics/basic`, OpenAI Compat API).
- **⚠️ Celery đã bị GỠ BỎ HOÀN TOÀN (xem §R).** Không còn service `worker`/`beat`, không còn `tasks/ingest.py`/`tasks/gdrive_task.py`/`services/kafka_consumer.py` (đã xóa khỏi repo). Toàn bộ ingestion giờ chạy qua 3 tiến trình asyncio nhẹ, Kafka-native: `file-watcher`, `ingest-worker`, `scheduler`.
- **Redis:** Message broker cho Kafka producer retry state + distributed lock/job-state manager (`job_store`) + buffer RAG Triad eval + state tracking đa nguồn (GDrive, Telegram).
- **Kafka (KRaft mode):** Event bus per-file, topic chính `document-file-events` liên kết mọi nguồn dữ liệu (GDrive, S3, Email, Telegram, Inotify) về một mối để xử lý.
- **Ollama:** Local LLM Server (GPU-accelerated, `OLLAMA_NUM_PARALLEL=4`) cung cấp `nomic-embed-text` (embedding) và LLM sinh câu trả lời (mặc định `qwen2.5:3b-instruct`).
- **Qdrant:** Vector database, named vectors (`dense` 768 chiều + `bm25` sparse) cho Hybrid Search.
- **Frontend (Next.js):** Dashboard theo dõi thời gian thực trạng thái Job, Pipeline Flow, DLQ, Connector (GDrive, S3, v.v.), và giao diện Chat RAG chuyên nghiệp.

## 2. Crucial Design Patterns & Mechanisms

### A. Kafka-Native Per-File Streaming Ingestion (THAY THẾ Celery chord)
**Files:** `src/app/services/ingestion_dispatch.py`, `src/app/workers/ingest_worker.py`, `src/app/schemas/streaming.py`

Kiến trúc cũ đã bị xóa hoàn toàn khỏi repo. Thay bằng streaming per-file thuần Kafka:
1. **Dispatch:** Các source emit **1 `FileIngestEvent`/1 file** vào topic `document-file-events` (key = `doc_id` → cùng file luôn về cùng partition).
2. **Consume:** `getmany()` kéo tối đa `INGEST_MAX_CONCURRENCY` message, xử lý **song song**, gọi thẳng `process_document_file()` cho **RIÊNG 1 file** — RAM bounded, không OOM.
3. **Fan-in:** Mỗi worker tự `job_store.increment_and_maybe_finalize()` sau khi xử lý xong 1 file.
4. **At-Least-Once:** Chỉ commit offset Kafka SAU KHI mọi file trong batch đã an toàn.
5. **Retry + DLQ:** Lỗi hạ tầng retry tại chỗ; lỗi file đẩy thẳng `document-file-dlq`.

### B. Distributed Locking & Double-Dispatch Prevention
To prevent a user from calling `/ingest/run` multiple times while a job is already processing the folder, the system implements a strict locking mechanism via Redis (`job_store.py`).

### C. Smart Parser, Unicode Normalization & OCR Fallback
**File:** `src/app/services/parser_service.py`
The system attempts to read documents via text-layers first (fastest) and automatically falls back to OCR if the document is a scanned image. All extracted text is normalized using `unicodedata.normalize("NFC", text)` (tối ưu Tiếng Việt).

### D. Missing Result Detection (Deduplication)
In distributed systems, callbacks can sometimes miss results if a worker hard-crashes. The system deduplicates incoming results and compares against `docs_total` stored in Redis.

### E. UI-Ready Chunking Strategy
**File:** `src/app/services/chunking_service.py`
Uses LangChain's `RecursiveCharacterTextSplitter`. Automatically tracks coordinates (`char_start` and `char_end`) for frontend UI highlighting.

### F. Embedding and Qdrant Upsert (Deterministic IDs)
The Qdrant Point ID is generated deterministically: `make_point_id(source, chunk.index)` (an MD5 hash of filename + index) to avoid duplicating data.

### G. Asynchronous API Flow & Auto-Polling
**File:** `scripts/test_e2e_async.sh` & `src/app/api/routes/ingest.py`
Because ingestion relies on heavy LLM computations via Ollama, the API avoids synchronous timeouts by using an asynchronous flow (`POST /ingest/run` -> returns JSON `{"job_id": "...", "status": "queued"}`).

### H. Immutable Retry Mechanism & Fault Tolerance
**File:** `src/app/api/routes/jobs.py`
The system exposes a `POST /jobs/{failed_job_id}/retry` endpoint. The retried job receives a new ID (`retry-<original_uuid>`), keeping the original history immutable.

### I. Identity-Based Deduplication
Before chunking and embedding, the system calculates a `content_hash`. If it matches vectors in Qdrant, it skips processing (`skipped_duplicate`).

### J. Real-time Monitoring
Flower was removed. Monitoring is now handled by the **Next.js Dashboard** which pulls real-time stats directly from Redis job tracking and DLQ endpoints.

### K. Conversational RAG & Multi-Query Architecture
**Files:** `rag_service.py`, `multi_query_service.py`, `memory_service.py`, `ollama_client.py`
Uses a 3-pillar design:
1. **Multi-Query Retrieval:** Rewrites queries, NFC deduplication, isolated concurrency.
2. **Context Memory:** Redis sliding window (30-minute TTL).
3. **RAG Orchestration & Guardrails:** Enforces `RAG_MIN_SCORE`. Centralized HTTP Resilience (OllamaClient).

### L. Distributed Tracing & Log Context UUID
Uses `contextvars.ContextVar("job_id")` and `logging.setLogRecordFactory` to prepend `[job_id: <UUID>]` to logs.

### M. Batch Embedding Optimization
Ingestion chunks are grouped into batches of 64 (`EMBED_BATCH_SIZE`). Eliminates single-chunk HTTP round-trip overhead.

### N. Real-time Streaming Response (Server-Sent Events)
Exposes `POST /rag/stream` returning a FastAPI `StreamingResponse` using SSE (`text/event-stream`).

### O. Advanced Hybrid Search (Dense + BM25 Sparse Vector + RRF Fusion)
Implements Reciprocal Rank Fusion (RRF) on Python app-level to merge dense (`nomic-embed-text`) and sparse (`FastEmbed` BM25) rankings.

### P. Pluggable Reranker Architecture
Implements a Strategy Pattern for post-retrieval reranking configured via `.env` (`RERANKER_TYPE` = `onnx` | `cohere` | `none`).

### Q. One-Command Bootstrapper
`make up` automatically checks environment, launches stack, waits for `/ready`, pulls Ollama models.

### R. Local Real-time Watcher (inotify)
**File:** `src/app/workers/file_watcher.py`
Container riêng, dùng `watchdog` bắt `on_closed` (tín hiệu ghi xong file). Debounce 2s rồi emit `FileIngestEvent`.

### S. Google Drive Sync
**File:** `src/app/services/gdrive_change_detector.py`
- Stream Mode: `rclone lsjson -R --hash` lấy metadata (không tải file), diff với Redis state `gdrive:seen`, emit `FileIngestEvent(remote_ref=...)`.
- Ingest worker tải 1 file duy nhất bằng `rclone copyto` vào thư mục tạm và xử lý.

### T. Google Drive Push Notifications (Real-time webhook)
**Files:** `gdrive_watch_service.py`, `webhooks.py`, `tunnel_registrar.py`
Đăng ký `changes.watch()` qua Cloudflare Tunnel ASGI app (`webhook_receiver.py`). Tự động renew kênh và dò URL Tunnel.

### U. S3 Bucket Synchronization (Event Notification → SQS Long-Poll)
**Files:** `src/app/services/s3_watch_service.py`, `config/localstack-init/01-init.sh`
Cơ chế ingest từ S3 hoàn toàn real-time (không dùng vòng lặp poll tĩnh):
1. **S3 Event Notification:** Bucket (AWS hoặc LocalStack) tự động đẩy sự kiện (ObjectCreated, ObjectRemoved) vào hàng đợi SQS.
2. **SQS Long-Poll:** Sử dụng `receive_message(WaitTimeSeconds=...)` để block luồng hiệu quả cho đến khi có sự kiện xuất hiện, giảm thiểu HTTP calls lãng phí.
3. **Emit-then-Ack:** Chuyển đổi thành `FileIngestEvent` đưa vào Kafka. Chỉ gọi SQS `delete_message` (ack) SAU KHI event đã nằm an toàn trong Kafka.

### V. Telegram Integration (Bot Watcher)
**Files:** `src/app/services/telegram_watch_service.py`, `src/app/clients/telegram_client.py`
Tự động nạp tài liệu từ tin nhắn qua Telegram Bot:
1. **Poll Updates:** `TelegramWatchService` chạy ngầm để lấy `getUpdates` từ Telegram API.
2. **Bóc tách Tệp:** Trích xuất Document đính kèm (PDF/DOCX) hoặc Photo (OCR fallback).
3. **Tracking:** Ghi nhận `last_update_id` vào Redis để đảm bảo không tải lại tin nhắn cũ khi khởi động lại.

### W. Email Ingestion (IMAP Watcher)
**File:** `src/app/services/email_watch_service.py`
Nạp các file đính kèm trực tiếp từ hộp thư người dùng:
1. **IMAP IDLE / Poll:** Kết nối IMAP an toàn, quét email `UNSEEN`.
2. **Xử lý MIME:** Bóc tách file đính kèm hợp lệ (theo whitelist định dạng), loại bỏ ảnh chữ ký rác. Tải file về RAM/Temp và tạo event vào Kafka.

### X. Next.js Frontend Dashboard
**File:** `src/frontend/`
Thay vì chỉ gọi API qua Postman hay Curl, dự án cung cấp bộ Dashboard hoàn chỉnh:
- **Ngôn ngữ / Framework:** Next.js, React, TypeScript, TailwindCSS.
- **Real-time Monitoring:** Kết nối WebSocket / SSE để vẽ đồ thị theo dõi Pipeline Flow, Job Tracker, System Health, và bảng DLQ.
- **RAG Triad Chart:** Hiển thị biểu đồ đo lường chất lượng hệ thống RAG (Context Relevance, Answer Relevance, Groundedness).

## 3. Directory Layout Deep-Dive
- `src/app/api/`: FastAPI routes (`/ingest/run`, `/rag/stream`, `/eval`, `/webhooks`, OpenAI Compat API).
- `src/app/workers/`: **Tiến trình ngầm Kafka-native (Thay Celery):** `ingest_worker.py`, `file_watcher.py`, `scheduler.py`, `webhook_receiver.py`, `tunnel_registrar.py`.
- `src/app/core/`: Singletons (`job_store`, `OllamaClient`, `KafkaProducerClient`).
- `src/app/services/`: Business logic thuần Python (Chunking, Parsing, Hybrid Retrieval, GDrive/S3/Telegram/Email Detectors, Reranking, Memory).
- `src/frontend/`: Toàn bộ mã nguồn giao diện Dashboard Next.js.
- `tests/`: pytest suite (227+ test) — Bao phủ đầy đủ các connector S3, Email, Telegram, GDrive.

## 4. Operational Summary
If you (Claude) need to debug or extend this system:
1. **Thêm 1 nguồn mới (S3, webhook...):** KHÔNG cần sửa `ingest_worker.py` — chỉ cần viết 1 script / service tự phát `FileIngestEvent` vào Kafka topic `document-file-events`. Worker sẽ nhận lệnh tải về thư mục tạm và chạy toàn bộ Pipeline.
2. **Debug luồng ingest per-file:** Xem log `docker compose logs file-watcher ingest-worker scheduler`; kiểm tra DLQ topic `document-file-dlq`; giao diện Dashboard Next.js.
3. **Frontend Development:** Chạy `make dash-dev` (port 3001) để sửa code giao diện với Hot Reload. Dữ liệu mock tự sinh trong lúc code UI mà không cần bật full stack (tuỳ chỉnh).
4. **GDrive/S3 sync chậm:** Xem cấu hình `.env` cho thời gian Poll. Ưu tiên stream mode và SQS long-poll.
5. **Changing LLM/Vector size:** Update `.env` (`OLLAMA_EMBED_MODEL`/`OLLAMA_LLM_MODEL` và `VECTOR_SIZE`). Qdrant collection phải tạo lại nếu đổi vector size.
