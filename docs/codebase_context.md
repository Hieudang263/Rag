# Codebase Context & Deep Technical Dive: Document Ingestion Pipeline

This document provides a highly detailed, technical overview of the Document Ingestion Pipeline. It goes beyond the high-level architecture to explain *how* the system is implemented, highlighting crucial design patterns, code snippets, and edge cases to give Large Language Models (like Claude) a complete understanding of the codebase without needing to read every file.

## 1. High-Level Architecture
- **API (FastAPI):** Exposes REST endpoints (`/ingest/run`, `/ingest/preview`, `/jobs/{job_id}`).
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

## 3. Directory Layout Deep-Dive
- `src/app/api/`: FastAPI routes (`/ingest/run` triggers Celery; `/ingest/preview` runs `parser_service` synchronously).
- `src/app/core/`: Initializes Singletons (`job_store`, `celery_app`, config).
- `src/app/services/`: Pure Python logic (no web/celery dependencies). Extremely unit-testable.
- `src/app/tasks/`: Celery task definitions binding services together.
- `tests/`: Extensive pytest suite mocking the OCR and testing distributed locking locally.
- `scripts/`: E2E async polling tests and environment bootstrapping.

## 4. Operational Summary
If you (Claude) need to debug or extend this system:
1. **Adding a new file format:** Update `parser_service.py` (`SUPPORTED_EXTENSIONS` and the `parse_file` dispatcher).
2. **Changing LLM/Vector size:** Update `.env` (`OLLAMA_EMBED_MODEL` and `VECTOR_SIZE`). Qdrant collection must be re-created if vector size changes.
3. **Debugging ingestion getting stuck:** Look into Redis (`redis-cli get lock:inbox` or `all_jobs`) and the Celery worker logs. The `FolderReader` or a specific file might be causing a silent hang if an exception isn't caught properly in the subtask.
