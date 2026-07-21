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

Để đảm bảo hệ thống ở trạng thái hoàn toàn sạch sẽ, không bị ảnh hưởng bởi dữ liệu cũ, thực hiện dọn dẹp trước khi khởi động:

```bash
# 1. Tắt toàn bộ hệ thống
docker compose down

# 2. Xóa sạch các volume dữ liệu cũ (giữ lại fptwsl_ollama_models để tránh tải lại AI model)
docker volume rm fptwsl_qdrant_storage fptwsl_redis_data fptwsl_flower_data

# 3. Tạo file .env nếu chưa có
cp .env.example .env

# 4. Khởi động và build lại toàn bộ Stack
docker compose up --build -d
```

> [!IMPORTANT]
> Sau khi sửa code (đặc biệt phần **OCR**) phải **rebuild image**: `docker compose up --build -d`.

**Pull model (chỉ 1 lần):**
```bash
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
python3 scripts/test_streaming.py
```
*Hoặc gọi cURL xem luồng dữ liệu thô (raw SSE):*
```bash
curl -N -X POST http://localhost:8000/rag/stream \
  -H "Content-Type: application/json" \
  -d '{"question": "Chào bạn, hãy giới thiệu sơ lược về bản thân."}'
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

## 5. Hạn chế & Bước tiếp theo (Next Steps)

1. **Sprint tiếp theo (RAG & Rerank):**
   * Xây dựng `/rag/ask` — ghép các chunk mà `/search` tìm được thành ngữ cảnh, đưa cho Ollama sinh câu trả lời kèm trích dẫn.
   * **Cài đặt Celery Rerank Task:** Thêm một task chuyên biệt dùng Cross-Encoder để xếp hạng lại độ liên quan của các chunks.
2. **Nâng cấp Tìm kiếm Lai (Hybrid Search):**
   * Cấu hình thêm Sparse Vector (BM25) trong Qdrant kết hợp thuật toán RRF.
3. **Bảo mật:** Bổ sung API Key cho các endpoint nhạy cảm.
4. **Giao diện (UI):** Tích hợp Open WebUI hoặc giao diện Chat tùy chỉnh.
