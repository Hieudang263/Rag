# Setup & Demo Guide (GPU WSL2, Kafka Stream-Native & Self-Healing RAG)

Tài liệu này hướng dẫn chi tiết cách thiết lập môi trường, yêu cầu phần cứng GPU, cách khởi chạy hệ thống, kiểm thử và thực hiện các kịch bản demo trực tiếp cho sản phẩm **Document Ingestion Pipeline (Stream-Native, Async & Self-Healing)**.

> **🌟 ĐIỂM NHẤN KIẾN TRÚC HIỆN TẠI:**
> Hệ thống đã chuyển đổi hoàn toàn từ mô hình Celery Batch Polling sang **Kafka-Native Streaming** (với 3 tiến trình asyncio độc lập: `fpt-scheduler`, `fpt-ingest-worker`, `fpt-file-watcher`), hỗ trợ **xử lý song song GPU**, **tải tạm thời từ Google Drive (ephemeral copyto - không tốn đĩa local)**, **tự phục hồi dữ liệu (Self-Healing)** và **theo dõi trạng thái từng file trong Job**.

---

## 0. Chuẩn bị môi trường (Windows + WSL2 + Docker + GPU NVIDIA)

Môi trường mục tiêu: **Windows + WSL 2 (Ubuntu 22.04/24.04) + Docker Desktop (hoặc Docker Engine thuần) + GPU NVIDIA bắt buộc**.

### 0.1 Yêu Cầu Cấu Hình GPU trên WSL 2
Hệ thống **yêu cầu chạy trên GPU** để đạt hiệu năng embedding thời gian thực qua Ollama:
1. **Trên Windows:** Cài đặt driver NVIDIA chính thức mới nhất cho Windows (tự động hỗ trợ WSL 2).
2. **Cấu hình WSL (`~/.wslconfig` ở thư mục user Windows - `C:\Users\<user>\.wslconfig`):**
   ```ini
   [wsl2]
   gpuSupport=true
   memory=12GB
   ```
3. **Trong WSL / Docker Compose:** Container `fpt-ollama` trong `docker-compose.yml` đã được khai báo passthrough GPU:
   ```yaml
   deploy:
     resources:
       reservations:
         devices:
           - driver: nvidia
             count: all
             capabilities: [gpu]
   ```

> [!TIP]
> **Kiểm tra GPU trong WSL:** Chạy `nvidia-smi` trong WSL Terminal và `docker exec fpt-ollama nvidia-smi` sau khi khởi chạy container để đảm bảo GPU đang được sử dụng cho tính toán ma trận.

### 0.2 Cài Đặt Môi Trường Phát Triển (Poetry)
Dự án quản lý thư viện Python chuẩn bằng `pyproject.toml` và `poetry.lock`:
```bash
# 1. Cài đặt Poetry trên WSL
sudo apt update && sudo apt install -y python3-poetry

# 2. Cài đặt toàn bộ dependencies (bao gồm dev dependencies cho pytest)
poetry install

# 3. Chuẩn bị quyền thực thi cho các script
git config --global core.autocrlf true
sudo apt install -y dos2unix && dos2unix scripts/*.sh
```

---

## 1. Hướng Dẫn Khởi Động & Kiểm Tra Sức Khỏe (How to Run & Setup)

### 1.1 Khởi Động Toàn Bộ Hệ Thống (One-Command Startup)
Hệ thống sử dụng Docker Compose khởi chạy 10 service (`api`, `scheduler`, `ingest-worker`, `file-watcher`, `kafka`, `redis`, `qdrant`, `ollama`, ...):

```bash
# 1. Tạo file .env nếu chưa có
cp -n .env.example .env

# 2. Build và khởi chạy tất cả service ở chế độ ngầm (-d)
docker compose up --build -d
```

### 1.2 Kiểm Tra Sức Khỏe Các Dịch Vụ
```bash
# 1. Xem danh sách và trạng thái Healthcheck của 10 container
docker compose ps

# 2. Kiểm tra log của các Worker Stream-Native
docker compose logs -f scheduler ingest-worker file-watcher

# 3. Kiểm tra Readiness Probe (Xác nhận Qdrant & Ollama sẵn sàng)
curl -s http://localhost:8000/ready | jq .
```

### 1.3 Cấu Hình Google Drive Rclone Connector (`./config/rclone.conf`)
Để kết nối Google Drive, chỉnh sửa file `./config/rclone.conf`:
```ini
[gdrive]
type = drive
scope = drive.readonly
token = {"access_token":"...","token_type":"Bearer","refresh_token":"...","expiry":"..."}
```
Kiểm tra kết nối Rclone thành công bằng lệnh metadata nháy nháy (`lsjson`):
```bash
docker exec fpt-scheduler rclone lsjson gdrive: --max-depth 1
```

---

## 2. Kiểm Thử Hệ Thống & Tự Động Hóa (System & E2E Testing)

Hệ thống sử dụng `pytest`, `pytest-asyncio`, `fakeredis`, và `TestClient` để kiểm thử tự động toàn diện. Toàn bộ các script kiểm thử API/hệ thống nhỏ lẻ (`.sh`) đã được chuyển đổi sang chuẩn **Pytest Python modules (`.py`)** trong thư mục `tests/`:

### 2.1 Bộ Kiểm Thử Tự Động Pytest (`tests/*.py`)
```bash
# 1. Chạy toàn bộ bộ kiểm thử (201+ test cases - hoàn tất trong ~11s)
poetry run pytest tests/ -v

# 2. Kiểm thử sức khỏe hệ thống (/health, /ready, /metrics/basic)
poetry run pytest tests/test_system_health.py -v

# 3. Kiểm thử hỏi đáp AI RAG & bộ nhớ hội thoại (/rag/ask, /rag/chat, empty DB)
poetry run pytest tests/test_system_rag_cli.py -v

# 4. Kiểm thử tìm kiếm ngữ nghĩa Dense Retrieval (/search)
poetry run pytest tests/test_system_search.py -v

# 5. Kiểm thử luồng nạp tài liệu & thử lại Job thất bại (/ingest/run, /jobs/{id}/retry)
poetry run pytest tests/test_system_ingest_and_retry.py -v

# 6. Kiểm thử tính năng theo dõi trạng thái từng tệp trong Job (Item-level Status)
poetry run pytest tests/test_job_store.py tests/test_api_jobs.py -v
```

### 2.2 Các Script Kiểm Thử E2E & Hardening Quan Trọng (`scripts/*.sh`)
Các kịch bản kiểm thử tích hợp toàn trình (E2E), độ bền hệ thống (Hardening) và khởi động tự động vẫn được duy trì trong `scripts/`:
```bash
# Kiểm thử E2E bất đồng bộ toàn trình (Ingest -> Kafka -> Qdrant -> RAG)
bash scripts/test_e2e_async.sh

# Kiểm thử luồng Ingestion Stream-Native
bash scripts/test_stream_ingest_e2e.sh

# Kiểm thử độ bền (Hardening / Network Drop / Fail-Fast)
bash scripts/test_hardening_e2e.sh

# Kiểm thử nạp thông minh Incremental & Dedup
bash scripts/test_incremental_e2e.sh
```

---

## 3. Kịch Bản Demo Trực Tiếp (Live Demo Scenarios)

### Bước 1: Xem trước nội dung đa định dạng (Smart Parser & OCR)
Bạn có thể thả file PDF, DOCX, CSV hoặc ảnh chụp hóa đơn (chứa chữ để thử Tesseract OCR) vào thư mục `data/inbox/` để xem kết quả parse không cần nạp vào DB:
```bash
# Xem trước nội dung văn bản bóc tách
curl -s 'http://localhost:8000/ingest/preview?source=test_rules.csv' | jq .
```

### Bước 2: Kích hoạt Nạp Dữ Liệu & Theo Dõi Tiến Độ Từng File (Item-Level Tracking)
Hệ thống có 3 cách kích hoạt nạp tài liệu:
- **Tự động theo chu kỳ (Stream-Native):** `fpt-scheduler` tự động quét sự thay đổi trên Google Drive mỗi 20 giây và phát sự kiện `CREATED / MODIFIED / REMOVED` vào Kafka.
- **Tải lên tài liệu qua HTTP API (`POST /ingest/upload`):**
  ```bash
  # Tải lên file mới và nạp tự động vào hệ thống
  curl -X POST -F "files=@demo_doc.pdf" 'http://localhost:8000/ingest/upload?auto_run=true' | jq .

  # Kiểm thử chế độ xem trước (Dry-run Mode - ước tính chunk/vector mà không ghi Qdrant)
  curl -X POST -F "files=@demo_doc.pdf" 'http://localhost:8000/ingest/upload?dry_run=true' | jq .
  ```
- **Kích hoạt nạp toàn bộ thư mục `data/inbox/`:**
  ```bash
  # Gọi API nạp ngay lập tức toàn bộ thư mục
  curl -X POST http://localhost:8000/ingest/run
  # Trả về JSON chứa job_id, ví dụ: {"job_id": "gdrive-sync-5a047398", ...}
  ```

#### Xem danh sách Job:
```bash
curl -s http://localhost:8000/jobs | jq .
```

#### Xem chi tiết Job kèm trạng thái từng file:
```bash
curl -s http://localhost:8000/jobs/gdrive-sync-5a047398 | jq .
```
*(Kết quả sẽ hiển thị `docs_total`, `docs_processed`, `docs_skipped`, ... và mảng `"files": [{ "filename": "book1.pdf", "status": "processed" }, ...]`)*

#### Xem riêng danh sách file & trạng thái xử lý trong Job:
```bash
curl -s http://localhost:8000/jobs/gdrive-sync-5a047398/files | jq .
```
- **Các trạng thái của file:**
  - `queued`: Đang chờ trong Kafka Topic.
  - `processing`: Worker đang tải file tạm từ Drive & gọi GPU embedding.
  - `processed`: Nạp thành công vào Qdrant.
  - `skipped`: Bỏ qua do không thay đổi MD5 Hash.
  - `updated`: Đã cập nhật vector mới khi nội dung file sửa đổi.
  - `failed`: Xử lý lỗi (chuyển tiếp sang DLQ).

### Bước 3: Demo Tính Năng Tự Phục Hồi & Xóa Vector Mồ Côi (Self-Healing & Orphan Cleanup)
1. **Thử nghiệm thêm tệp trên Google Drive:**
   - Đăng tải 1 file mới lên Google Drive.
   - Trong vòng 20 giây, kiểm tra log `docker compose logs -f scheduler ingest-worker` $\rightarrow$ thấy sự kiện `CREATED` được phát, file tải tạm về, tạo vector trên Qdrant và xóa file tạm.
2. **Thử nghiệm xóa tệp trên Google Drive (Orphan Vector Purging):**
   - Xóa file khỏi Google Drive.
   - Trong chu kỳ 20 giây tiếp theo, `fpt-scheduler` phát hiện file bị xóa so với danh sách trong Qdrant $\rightarrow$ phát sự kiện `REMOVED` $\rightarrow$ Worker xóa điểm vector khỏi Qdrant an toàn.
3. **Kiểm tra tổng số điểm vector trong Qdrant:**
   - Gọi cURL kiểm tra số lượng vector thực tế trong collection `documents`:
     ```bash
     curl -s -X POST http://localhost:6333/collections/documents/points/count \
       -H "Content-Type: application/json" -d '{}' | jq .
     ```

### Bước 4: Demo Tìm Kiếm Ngữ Nghĩa & Hybrid RAG Search
1. **Tìm kiếm top-k chunk với Hybrid RRF Fusion:**
   ```bash
   curl -s -G 'http://localhost:8000/search' \
     --data-urlencode 'q=công ty làm về lĩnh vực gì' \
     --data-urlencode 'top_k=3' | jq .
   ```
2. **Hỏi đáp RAG Core (có Citations và Token Usage):**
   ```bash
   curl -s -X POST http://localhost:8000/rag/ask \
     -H "Content-Type: application/json" \
     -d '{"question": "Hãy tóm tắt nội dung chính của các tài liệu trong hệ thống."}' | jq .
   ```

### Bước 5: Demo Hội Thoại Nhớ Ngữ Cảnh & Streaming (SSE Typewriter)
```bash
# Chat hội thoại nhớ ngữ cảnh theo Session ID
curl -s -X POST http://localhost:8000/rag/chat \
  -H "Content-Type: application/json" \
  -d '{"session_id": "demo-session-1", "question": "Chào bạn, hệ thống RAG hoạt động ra sao?"}' | jq .

# Xem phản hồi phát luồng từng từ (Server-Sent Events)
curl -N -X POST http://localhost:8000/rag/stream \
  -H "Content-Type: application/json" \
  -d '{"question": "Giải thích chi tiết về kiến trúc Kafka trong hệ thống."}'
```

---

## 4. Khắc Phục Sự Cố Nhanh (Troubleshooting)

| Lỗi Thường Gặp | Nguyên Nhân | Cách Xử Lý |
| :--- | :--- | :--- |
| `libnvidia-ml.so.1: cannot open shared object file` | Chưa cấu hình GPU trong WSL 2 hoặc tắt GPU trên host | Thêm `gpuSupport=true` trong `~/.wslconfig` trên Windows và chạy lệnh `wsl --shutdown` rồi mở lại. |
| `No space left on device` hoặc Tràn ổ cứng | File tạm rclone chưa xóa sau crash | Kiểm tra thư mục `/tmp` trong container `fpt-ingest-worker`. Pipeline mới dùng khối `finally` đảm bảo 100% tự dọn dẹp file tạm. |
| `Job status cứ running hoài` | Worker bị ngắt giữa chừng khi file đang processing | Kiểm tra log DLQ hoặc chờ TTL của khoá `job_files:{job_id}` và cờ `in_flight` giải phóng (1 giờ). |
| `404 Job not found` khi kiểm tra `/files` | Job ID bị nhập sai hoặc Redis bị reset | Chạy `curl http://localhost:8000/jobs` để xem danh sách ID hợp lệ. |
