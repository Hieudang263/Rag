# Cách chạy & Kiểm thử — theo từng module

Tài liệu **cách chạy duy nhất** của dự án: setup môi trường + chạy stack + kiểm thử từng module. Phần **lý thuyết** không nằm ở đây — xem [theory.md](theory.md).

## Mục lục
- [0. Chuẩn bị môi trường (WSL2 + Docker)](#0-chuẩn-bị-môi-trường-wsl2--docker)
- [1. Chạy toàn bộ stack](#1-chạy-toàn-bộ-stack)
- [2. Chạy unit test (chung)](#2-chạy-unit-test-chung)
- [3. Kiểm thử theo module](#3-kiểm-thử-theo-module)
  - [Chunking](#chunking)
  - [Identity & Incremental](#identity--incremental)
  - [Job System](#job-system)
  - [Jobs API](#jobs-api)
  - [Parsing & OCR](#parsing--ocr)
- [4. Smoke test qua API (curl)](#4-smoke-test-qua-api-curl)
- [5. Khắc phục sự cố nhanh](#5-khắc-phục-sự-cố-nhanh)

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
- **Port**: Ollama `11434`, Qdrant `6333/6334`, API `8000`, Redis `6379` — đừng chạy song song bản Windows và container cùng cổng.
- **Virtualenv**: KHÔNG dùng `.venv` của Windows (`Scripts/python.exe`) trên WSL. Tạo venv riêng cho Linux:
  ```bash
  python3 -m venv .venv-wsl
  source .venv-wsl/bin/activate
  pip install --upgrade pip
  pip install -r requirements.txt          # requirements.txt ở THƯ MỤC GỐC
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

## 1. Chạy toàn bộ stack

```bash
cp .env.example .env                 # tạo .env (giá trị mặc định dùng được ngay)
docker compose up --build -d         # build + chạy qdrant, ollama, redis, worker, api
docker compose ps                    # đợi qdrant/ollama healthy

# Pull model (chỉ 1 lần)
docker exec -it fpt-ollama ollama pull llama3.2
docker exec -it fpt-ollama ollama pull nomic-embed-text

docker exec fpt-ollama ollama list   # phải thấy cả hai model

curl http://localhost:8000/ready     # cả 3 dependency ok → sẵn sàng
```

> [!IMPORTANT]
> Sau khi sửa code (đặc biệt phần **OCR**) phải **rebuild image**: `docker compose up --build -d`. Compose chỉ mount `data/inbox`, còn code và binary (tesseract/poppler) được `COPY`/`pip install` lúc **build**.

Quản lý:
```bash
docker compose down       # dừng, giữ data volume
docker compose up -d      # chạy lại (không build)
docker compose down -v    # xoá cả data (phải pull model lại)
```

---

## 2. Chạy unit test (chung)

Test viết bằng **pytest**, dùng **`fakeredis`** giả lập Redis nên **không cần bật Docker** cho hầu hết test.

> [!NOTE]
> `pyproject.toml` đã khai báo `[tool.pytest.ini_options] pythonpath = ["src"]` → chạy pytest từ **thư mục gốc** là đủ, **KHÔNG cần** tự set `PYTHONPATH=src`.

```bash
source .venv-wsl/bin/activate
pip install -r requirements.txt      # gồm pytest, fakeredis...

pytest tests/ -v                     # chạy toàn bộ test
```

Nếu chạy pytest ở môi trường không đọc `pyproject.toml` (hiếm), fallback: `PYTHONPATH=src pytest tests/ -v`.

---

## 3. Kiểm thử theo module

Mỗi module có file test riêng trong `tests/`. Lý thuyết tương ứng ở [theory.md](theory.md).

### Chunking
```bash
pytest tests/test_chunking_service.py -v
# Chỉ 1 nhóm/1 case:
pytest tests/test_chunking_service.py -k "TestChunkerInit" -v
```
Kiểm tra: khởi tạo hợp lệ/không hợp lệ (size ≤ 0, overlap < 0, overlap ≥ size), văn bản ngắn/rỗng, không có chunk vượt `chunk_size`, index tăng dần, idempotency.

### Identity & Incremental
```bash
pytest tests/test_identity_service.py -v
```
Kiểm tra: 2 file khác tên cùng nội dung → cùng `content_hash`; file sửa nội dung → hash khác (xác nhận hash trên **nội dung**, không phải tên).

### Job System
```bash
pytest tests/test_job_store.py tests/test_job_manager.py -v
```
Kiểm tra: máy trạng thái một chiều `queued → running → succeeded/failed`, chặn nhảy cóc/lùi trạng thái.

### Jobs API
```bash
pytest tests/test_api_jobs.py -v          # automated (fakeredis + TestClient, mock send_task)
```
End-to-end thủ công (cần Redis + API chạy thật):
```bash
docker compose up -d redis
cd src && uvicorn app.main:app --reload --host 0.0.0.0 --port 8000    # terminal 1
# terminal 2:
pytest tests/test_manual_jobs.py -v
```

### Parsing & OCR
```bash
pytest tests/test_parser_service.py tests/test_reader_service.py tests/test_ocr_service.py -v
```
Kiểm tra: PDF/DOCX text-based → text đúng UTF-8; file rỗng/scan → `[]` + warning (không crash); file corrupt → skip; OCR (mock engine) cho ảnh. File mẫu PDF/DOCX/ảnh được **sinh runtime** trong `conftest.py` (không commit binary).

> [!TIP]
> Test OCR **thực tế** (không mock): cần rebuild image có tesseract/poppler, đặt ảnh/PDF scan vào `data/inbox/` rồi gọi `/ingest/preview?source=<file>` để xem text OCR.

---

## 4. Smoke test qua API (curl)

```bash
# Liveness / Readiness
curl http://localhost:8000/health
curl http://localhost:8000/ready

# Xem plain text sau parse (không gọi Ollama/Qdrant)
curl 'http://localhost:8000/ingest/preview'
curl 'http://localhost:8000/ingest/preview?source=<tên_file>'

# Ingest bất đồng bộ → trả job_id
curl -X POST http://localhost:8000/ingest/run

# Theo dõi job
curl http://localhost:8000/jobs/<job_id>
curl 'http://localhost:8000/jobs?status=failed&limit=20'
curl -X POST http://localhost:8000/jobs/<job_id>/retry
```

Script tự động có sẵn trong `scripts/`: `test_health.sh`, `test_ingest.sh`, `test_rag.sh`, `test_e2e_async.sh`.

---

## 5. Khắc phục sự cố nhanh

| Lỗi | Nguyên nhân | Xử lý |
| :--- | :--- | :--- |
| `port is already allocated` | Cổng 11434/8000/6379 bị chiếm trên Windows | Tắt app đang chiếm cổng (Ollama Tray / Task Manager) |
| `Connection refused` tới Ollama | Chưa set `OLLAMA_HOST=0.0.0.0` hoặc thiếu `host.docker.internal` | Set biến trên Windows + thêm `extra_hosts` trong compose |
| `ModuleNotFoundError: No module named 'app'` | Thiếu pythonpath khi chạy pytest | Chạy từ gốc (pyproject đã có `pythonpath`), hoặc `PYTHONPATH=src pytest ...` |
| `exec format error` khi chạy `.sh` | File lưu CRLF của Windows | `dos2unix <file>` |
| OCR không ra text sau khi đổi code | Chưa rebuild image (thiếu tesseract/poppler) | `docker compose up --build -d` |
| `/ready` báo model lỗi | Chưa pull model Ollama | `docker exec fpt-ollama ollama pull <model-name>` |
