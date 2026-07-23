# Setup & Demo Guide

Tài liệu này hướng dẫn chi tiết cách thiết lập môi trường, chạy hệ thống, kiểm thử (unit test) và thực hiện các kịch bản demo trực tiếp cho sản phẩm **Document Ingestion Pipeline**.

> **🌟 ĐIỂM NHẤN ĐẶC BIỆT (OVER-DELIVERY):**
> Dù tiến độ lý thuyết mới ở Sprint 2, nhưng thực tế mã nguồn hiện tại đã hoàn thiện sớm và bao phủ luôn cả các yêu cầu kỹ thuật khắt khe của **Sprint 3 (Async Jobs)**, **Sprint 5 (Readiness)** và **Sprint 6 (Reliability Hardening)**.

---

## 0. Chuẩn bị môi trường (WSL2 + Docker)

Môi trường mục tiêu: **Windows + WSL2 + Docker Desktop** (bật WSL Integration cho distro đang dùng).

> [!TIP]
> **Ollama — nên dùng bản cài trên Windows** để tận dụng GPU (nhanh hơn nhiều so với Ollama trong Docker chạy CPU):
> 1. Trên Windows đặt biến hệ thống `OLLAMA_HOST=0.0.0.0`, khởi động lại app Ollama (Quit ở System Tray rồi mở lại).
> 2. Trong `.env` / compose trỏ `OLLAMA_URL`:
>    - Từ Docker container: `http://host.docker.internal:11434`
>    - Từ WSL (không Docker): `http://localhost:11434`
> 3. Nếu dùng Ollama Windows thì comment/bỏ service `ollama` trong `docker-compose.yml` để tránh chiếm cổng `11434`.

**Xung đột cần tránh:**
- **Port**: Ollama `11434`, Qdrant `6333/6334`, API `8000`, Redis `6379`, Flower `5555` — đừng chạy song song bản Windows và container cùng cổng.
- **Cài đặt Môi trường (Ưu tiên dùng Poetry)**: KHÔNG dùng `.venv` của Windows (`Scripts/python.exe`) trên WSL. Dự án quản lý dependency chuẩn qua `pyproject.toml` và `poetry.lock`. Cài đặt môi trường theo 2 bước:
  ```bash
  # 1. Cài đặt Poetry trên WSL (nếu chưa cài)
  sudo apt update && sudo apt install -y python3-poetry
  # (Hoặc cài qua pip: pip install poetry)

  # 2. Cài đặt toàn bộ dependencies (bao gồm cả dev group: pytest, pytest-asyncio)
  poetry install
  ```
- **CRLF vs LF**: file `.sh` lưu CRLF sẽ lỗi trên WSL. Xử lý:
  ```bash
  git config --global core.autocrlf true
  sudo apt install -y dos2unix && dos2unix scripts/*.sh
  ```

Kiểm tra môi trường trước khi chạy:
```bash
bash scripts/bootstrap.sh    # check WSL2 active, Docker daemon, RAM >= 3GB
```

---

## 1. Khởi động & Kiểm tra sức khỏe

### 🚀 Khởi động một-chạm (One-Command Bootstrapper — Khuyên dùng)
Hệ thống hỗ trợ khởi động toàn bộ Stack, kiểm tra môi trường, chờ dịch vụ và tự động pull 2 AI models (`llama3.2` & `nomic-embed-text`) chỉ với **ĐÚNG 1 CÂU LỆNH**:

```bash
make up
# Hoặc chạy qua shell script:
./run_project.sh
```

---

### 🛠 Cấu hình Reranker linh hoạt (`.env`)
Bạn có thể chuyển đổi chế độ Reranker linh hoạt trong file `.env` ([config.py](file:///home/hieudang2603/bach%20khoa/FPT%20wsl/src/app/core/config.py)):
- `RERANKER_TYPE=onnx` *(Mặc định local - Dùng ONNX Quantized BGE-Reranker, RAM < 200MB)*
- `RERANKER_TYPE=cohere` *(Cloud SaaS API - Dùng Cohere SDK `cohere.ClientV2`, 0MB RAM)*
- `RERANKER_TYPE=none` *(Tắt Reranker, giữ nguyên thứ hạng Hybrid RRF)*

---

### 🧹 Khởi động thủ công (Manual Setup)
Để đảm bảo hệ thống ở trạng thái hoàn toàn sạch sẽ, không bị ảnh hưởng bởi dữ liệu cũ:

```bash
# 1. Tắt toàn bộ hệ thống
make down   # Hoặc docker compose down

# 2. Xóa sạch các volume dữ liệu cũ (giữ lại hoibantron-document-ingestion-pipeline-with-monitoring_ollama_models để tránh tải lại AI model)
docker volume rm hoibantron-document-ingestion-pipeline-with-monitoring_qdrant_storage hoibantron-document-ingestion-pipeline-with-monitoring_redis_data hoibantron-document-ingestion-pipeline-with-monitoring_flower_data

# 3. Tạo file .env nếu chưa có
cp .env.example .env

# 4. Khởi động và build lại toàn bộ Stack
make up
```

> [!IMPORTANT]
> Sau khi sửa code (đặc biệt phần **OCR**) phải **rebuild image**: `docker compose up --build -d`.

**Pull model (chỉ 1 lần nếu không dùng `make up`):**
```bash
make models
# Hoặc thủ công:
docker exec -it fpt-ollama ollama pull llama3.2
docker exec -it fpt-ollama ollama pull nomic-embed-text
docker exec fpt-ollama ollama list   # phải thấy cả hai model
```

**Kiểm tra trạng thái sẵn sàng:**
```bash
# Kiểm tra Readiness (Qdrant, Ollama và AI Model đã sẵn sàng chưa)
curl http://localhost:8000/ready

# Kiểm tra chi tiết & đo độ trễ (Latency) tới Qdrant và Ollama
curl http://localhost:8000/health/detailed
```

---

## 2. Kiểm thử nội bộ (Unit Test & Module Test)

Test viết bằng **pytest** (hỗ trợ `asyncio` nhờ `pytest-asyncio`), dùng **`fakeredis`** giả lập Redis nên **không cần bật Docker** cho hầu hết test.
`pyproject.toml` đã khai báo `[tool.pytest.ini_options] pythonpath = ["src"]` → chạy pytest thông qua **Poetry** từ thư mục gốc:

```bash
poetry run pytest tests/ -v                      # Chạy toàn bộ test suite
```

Chi tiết theo từng module (Chạy độc lập để debug nhanh):
- **Chunking:** `poetry run pytest tests/test_chunking_service.py -v`
- **Identity & Incremental:** `poetry run pytest tests/test_identity_service.py -v`
- **Job System:** `poetry run pytest tests/test_job_store.py tests/test_job_manager.py -v`
- **Jobs API:** `poetry run pytest tests/test_api_jobs.py -v`
- **Parsing & OCR:** `poetry run pytest tests/test_parser_service.py tests/test_reader_service.py tests/test_ocr_service.py -v`
- **RAG & Guardrail:** `poetry run pytest tests/test_rag_service.py tests/test_rag_guardrail.py -v`
- **RAG Streaming:** `poetry run pytest tests/test_rag_stream.py -v`
- **Kafka Event Streaming:** `poetry run pytest tests/test_kafka.py -v`
- **Batch Embedding & Ingest:** `poetry run pytest tests/test_embedding_service.py tests/test_ingest_pipeline.py -v`

---

## 3. Kịch Bản Demo Trực Tiếp (Live Demo Scenario)

### Bước 1: Xem trước nội dung (Smart Parser & OCR)
Đưa các loại tài liệu (PDF, ảnh hóa đơn, Word, CSV) vào thư mục `data/inbox/`. Gọi API preview để thấy khả năng bóc tách đa định dạng — **không cần nạp thật, không tốn tài nguyên**.

```bash
# Xem danh sách toàn bộ file đã sẵn sàng để bóc tách
curl -s http://localhost:8000/ingest/preview

# Xem trước file CSV (structured data)
curl -s 'http://localhost:8000/ingest/preview?source=test_rules.csv'

# Xem trước hình ảnh chụp có chứa chữ (kích hoạt Tesseract OCR)
curl -s 'http://localhost:8000/ingest/preview?source=20211124_134735260_iOS.jpg'
```

### Bước 2: Ước tính trước khi nạp (Dry-run Mode — Sprint 2, task 2.6)
**Tính năng:** `dry_run=true` chạy đủ pipeline (đọc → chunk → embed thật) để **ước tính** số liệu, nhưng **KHÔNG** ghi vào Qdrant.

```bash
curl -s -X POST 'http://localhost:8000/ingest/run?dry_run=true' | python3 -m json.tool
```
*Kết quả JSON gồm `estimated_chunks`, `files_new`, `vectors_to_create`... Số lượng vector thực tế trong DB vẫn là 0.*

### Bước 3: Nạp tài liệu thật + Demo Khóa Thư Mục (Sprint 2 & Sprint 6)
**Nạp thật lần đầu tiên + Folder Lock (chống chạy trùng).**

```bash
# 1. Kích hoạt nạp tài liệu
curl -X POST http://localhost:8000/ingest/run
# Copy lại job_id trả về

# 2. Ngay lập tức bắn thêm 1 lần nữa (trong vòng vài giây)
curl -X POST http://localhost:8000/ingest/run
# Mong đợi: 409 Conflict — "A job is already running for this folder."

# 3. Theo dõi tiến độ job
curl -s http://localhost:8000/jobs/<job_id> | python3 -m json.tool
```
*(Tùy chọn) Chạy script E2E tự động: `bash scripts/test_e2e_async.sh`*

### Bước 3b: Đồng bộ & Nạp tự động từ Google Drive (Google Drive Sync Connector bằng Rclone)
**Tính năng:** Tải đệ quy toàn bộ tài liệu từ Google Drive (`GDRIVE_FOLDER_ID`) về `data/inbox/gdrive/` qua Rclone CLI (mount file `./config/rclone.conf`) và tự động bắn Kafka Event kích hoạt Ingestion Pipeline + Purge Vector nếu file bị xóa.

```bash
# 1. Kích hoạt đồng bộ bằng Makefile (dùng Folder ID mặc định trong .env):
make sync-gdrive

# 2. Hoặc truyền trực tiếp FOLDER_ID tùy chỉnh:
make sync-gdrive FOLDER_ID=12RVkpFhAmcMjs50-25Xj_BV7-wLSVjqW

# 3. Hoặc chạy script CLI Python trực tiếp:
poetry run python scripts/sync_gdrive.py <folder_id>
```

### Bước 4: Tìm kiếm ngữ nghĩa (Vector Search — Sprint 2, task 2.7)
**Tính năng:** Dense retrieval — nhập câu hỏi, embed qua Ollama, tìm các chunk gần nghĩa nhất trong Qdrant.

```bash
# Tìm kiếm với câu hỏi tiếng Việt
curl -s -G 'http://localhost:8000/search' \
  --data-urlencode 'q=công ty làm về lĩnh vực gì' \
  --data-urlencode 'top_k=3' | python3 -m json.tool
```

*(Khuyên dùng) Giao diện terminal trực quan:*
```bash
bash scripts/test_search.sh "công ty làm về lĩnh vực gì" 3
```

### Bước 5: Nạp thông minh — Chống trùng & Cập nhật (Incremental / Dedup — Sprint 2)
```bash
# 1. Tạo file mới & nạp lần đầu
echo "Đây là tài liệu demo incremental, phiên bản 1." > data/inbox/demo_incremental.txt
curl -s -X POST http://localhost:8000/ingest/run

# 2. Nạp LẠI y nguyên (không sửa gì) → phải SKIP
curl -s -X POST http://localhost:8000/ingest/run

# 3. Sửa nội dung → phải UPDATE (thay vector)
echo "Đã sửa nội dung sang phiên bản 2 hoàn toàn khác." > data/inbox/demo_incremental.txt
curl -s -X POST http://localhost:8000/ingest/run
```

### Bước 6: Phục hồi lỗi (Retry System — Sprint 6)
Khi job thất bại (ví dụ mất kết nối AI), API cho phép tạo lại job retry an toàn.
**Chạy nhanh qua script:**
```bash
bash scripts/test_retry.sh
```

### Bước 7: Quản lý & Lọc danh sách Job
```bash
# Liệt kê 5 job gần nhất
curl -s 'http://localhost:8000/jobs?limit=5&offset=0' | python3 -m json.tool

# Lọc chỉ lấy job thất bại
curl -s 'http://localhost:8000/jobs?status=failed' | python3 -m json.tool
```

### Bước 8: Giám sát Worker qua Flower
Mở trình duyệt: **http://localhost:5555** (User: `admin` / Pass: `admin123`).
Bạn có thể xem trực tiếp số worker, hàng đợi task, và traceback lỗi chi tiết nếu có task thất bại.

### Bước 9: Kiểm Thử Độ Bền (Hardening E2E Test Suite)
Chạy toàn bộ các kịch bản kiểm thử biên (Edge cases), phục hồi lỗi mạng ngắn hạn (Tenacity), và cấu hình sai (Fail-Fast):
```bash
bash scripts/test_hardening_e2e.sh
```

### Bước 10: Demo RAG Chat Streaming (Gõ chữ thời gian thực - SSE)
**Tính năng:** Trả về câu trả lời dưới dạng luồng dữ liệu Server-Sent Events (SSE), giúp UI hiển thị chữ nhảy từng từ thời gian thực (typewriter effect).
```bash
# Chạy script demo streaming trực tiếp trên Terminal:
python3 scripts/test_chat_e2e.py
```
*Hoặc gọi cURL xem luồng dữ liệu thô (raw SSE):*
```bash
curl -N -X POST http://localhost:8000/rag/stream \
  -H "Content-Type: application/json" \
  -d '{"question": "Chào bạn, hãy giới thiệu sơ lược về bản thân."}'
```

### Bước 11: Demo Hybrid Search & Pluggable Rerankers
**Tính năng:** Tìm kiếm kết hợp ngữ nghĩa (Dense Vector) và từ khóa chính xác (BM25 Sparse Vector) thông qua RRF Fusion, sau đó tinh lọc qua Cross-Encoder Reranker.
```bash
# 1. Chạy test suite riêng cho Hybrid Search & RRF Fusion:
poetry run pytest tests/test_hybrid_retrieve.py -v

# 2. Thử nghiệm thay đổi RERANKER_TYPE trong file .env:
# Đổi RERANKER_TYPE=onnx  -> Chạy BGE-Reranker ONNX local (RAM < 200MB)
# Đổi RERANKER_TYPE=cohere-> Chạy Cohere Cloud Rerank API (0MB RAM)
# Đổi RERANKER_TYPE=none  -> Tắt Reranker, dùng thứ hạng Hybrid RRF
```

---

## 4. Khắc phục sự cố nhanh

| Lỗi | Nguyên nhân | Xử lý |
| :--- | :--- | :--- |
| `port is already allocated` | Cổng 11434/8000/6379 bị chiếm trên Windows | Tắt app đang chiếm cổng |
| `Connection refused` tới Ollama | Chưa set `OLLAMA_HOST=0.0.0.0` | Set biến trên Windows + thêm `extra_hosts` trong compose |
| `ModuleNotFoundError: No module named 'app'` | Thiếu pythonpath khi chạy pytest | Chạy từ gốc, hoặc `PYTHONPATH=src pytest ...` |
| `exec format error` khi chạy `.sh` | File lưu CRLF của Windows | `dos2unix scripts/*.sh` |
| OCR không ra text sau khi đổi code | Chưa rebuild image | `docker compose up --build -d` |
| `/ready` báo model lỗi | Chưa pull model Ollama | `docker exec fpt-ollama ollama pull <model-name>` |

---

## 5. Các tính năng đã hoàn thiện trong phiên bản này

Dưới đây là danh sách các tính năng **đã được implement thành công** trong source code:

### RAG Pipeline & RAG Core
- **Endpoint RAG Core:** Dựng endpoint `POST /rag/ask` nhận `{question}`; sử dụng `httpx` async client gọi Ollama; ghép system prompt + context (lấy top-k chunk từ hàm search) + question theo cấu trúc thống nhất.
- **Quản lý Context Window:** Xử lý giới hạn context: nếu tổng token ước tính > 3000 → tự động truncate bớt chunk cuối; parse câu trả lời và số lượng token (usage) từ JSON response của Ollama; đo `latency_ms`.
- **RAG Confidence Guardrail (Nâng cao):** Kiểm tra `top_score` < `RAG_MIN_SCORE` TRƯỚC khi gọi Ollama → trả về "không tìm thấy", tiết kiệm chi phí gọi LLM.
- **Trích dẫn (Citations):** Gắn danh sách `sources[]` vào response, mỗi phần tử gồm `{source_file, doc_id, chunk_id, score, excerpt}` trích xuất trực tiếp từ các chunk gốc.
- **Ranking Guardrail:** Sắp xếp `sources` theo điểm `score` giảm dần; khi mức độ tự tin thấp → tự động set `sources = []`.
- **Multi-query retrieval:** Với câu hỏi phức tạp (nhiều từ), LLM tự sinh 2-3 sub-query đơn giản hơn; retrieve độc lập cho từng sub-query.
- **Deduplicate:** Loại bỏ trùng lặp kết quả theo `chunk_id`; ghi log và lưu các `sub_queries` đã dùng vào metadata của response.
- **Graceful Empty-Index:** Xử lý khi DB rỗng: `POST /rag/ask` sẽ trả về message báo chưa có dữ liệu ngay (không gọi LLM).

### Conversational Memory (Nhớ hội thoại)
- **Stateful Chat:** Dựng endpoint `POST /rag/chat` nhận `{session_id, question}`; lưu history trên Redis List (`session:{id}:history`) với cơ chế TTL 30 phút.
- **Sliding Window:** Tự động lấy 5 lượt hội thoại gần nhất đưa vào prompt, giúp LLM có thể hiểu và tham chiếu nội dung câu trước trong cùng một phiên chat.

### Observability & Logging
- **Token Tracking:** Parse chính xác `prompt_eval_count` và `eval_count` từ raw JSON của Ollama → trả về dict `token_usage {prompt_tokens, completion_tokens, total_tokens}` trong response `/rag/ask`.
- **Readiness Probe:** Dựng endpoint `GET /ready` verify kết nối trực tiếp đến Qdrant và Ollama (phân biệt rõ liveness vs readiness).
- **Structured JSON Logging:** Cấu hình logger xuất định dạng JSON trên toàn hệ thống; tự động gắn `X-Request-ID` vào mọi dòng log giúp tracing dễ dàng.
- **Request Tracing:** Dùng Middleware đảm bảo `X-Request-ID` xuất hiện đồng nhất trên cả server log lẫn HTTP Headers trả về cho Client.

### Docker Compose & Deployment
- **Healthcheck:** Bổ sung khối `healthcheck` gọi thẳng vào endpoint `/ready` cho service `api` ngay trong `docker-compose.yml`.
- **Bootstrapper:** Setup kịch bản khởi động một chạm (`bootstrap.sh`), tự động hóa quá trình kiểm tra mạng và pull model cho Ollama.

### Tự Động Hóa Kiểm Thử (Testing)
- **CLI Q&A Testing:** Viết script `test_rag.sh` mô phỏng kịch bản Q&A end-to-end (ingest → ask → verify citation) qua dòng lệnh.
- **Python E2E Test:** Lập trình kịch bản E2E Test tự động bằng Python (`test_chat_e2e.py`).

### Event-Driven Ingestion (Kafka Streaming)
- **Kafka Broker (KRaft Mode):** Tích hợp Apache Kafka chạy chế độ KRaft không phụ thuộc Zookeeper.
- **Async Consumer Service (`aiokafka`):** Tiêu thụ tin nhắn event theo cơ chế **At-Least-Once Commit Semantics** (chỉ commit offset SAU KHI Celery enqueue job thành công).
- **Dead Letter Queue (DLQ):** Tự động chuyển các tin nhắn bị lỗi/hỏng JSON sang topic `document-ingestion-dlq`.
- **FastAPI Producer Ingress:** Endpoint `POST /ingest/run` đóng vai trò Producer đẩy event vào Kafka, và endpoint `POST /ingest/event` hỗ trợ nhận webhook từ S3/CDC.

### Google Drive Sync Connector (Tích hợp Rclone & Reconciliation Engine)
- **Tối ưu hiệu năng bằng Rclone:** Sử dụng Rclone binary mạnh mẽ để đồng bộ đa luồng đệ quy toàn bộ file/subfolder từ Google Drive (`GDRIVE_FOLDER_ID`) về `data/inbox/gdrive/`. Cấu hình Rclone được mount từ `./config/rclone.conf` vào container.
- **Pre/Post-Sync Vector Reconciliation:** Tự động phát hiện các file bị xóa trên Google Drive bằng thuật toán so sánh tập hợp file trước/sau khi Rclone chạy, từ đó gọi `QdrantClient` gỡ bỏ sạch sẽ các vector tương ứng.
- **Trigger đa dạng:** Hỗ trợ lệnh một-chạm `make sync-gdrive` (có thể truyền `FOLDER_ID=...`), API `POST /ingest/gdrive`, và lịch chạy ngầm định kỳ qua Celery Beat.
- **Graceful Fallback:** Nếu thiếu `rclone.conf` hoặc `GDRIVE_ENABLED=false`, hệ thống tự động bỏ qua an toàn mà không làm crash ứng dụng.

---

## 6. Hạn chế & Bước tiếp theo (Next Steps)

1. Triển khai **Semantic Caching** để lưu cache các câu trả lời trên Redis.
2. Nâng cấp RAG lên **RAG Fusion (RRF)** và **HyDE (Hypothetical Document Embeddings)**.
3. Thiết lập API thu thập **Metrics** cho Prometheus (`/metrics/basic`).
4. Cấu hình **Giới hạn Tài nguyên (Resource Constraints)** cho các container.
