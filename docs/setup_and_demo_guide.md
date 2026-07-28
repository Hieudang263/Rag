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

## 1. Hướng Dẫn Khởi Động & Vận Hành Bằng Makefile (Makefile Operations Guide)

Hệ thống hỗ trợ bộ lệnh **Makefile một-chạm (One-Touch Makefile Commands)** giúp tự động hóa toàn bộ quy trình khởi động, kiểm tra sức khỏe, kéo mô hình AI, nạp dữ liệu, reindex và theo dõi log.

### 1.1 Danh Sách Lệnh Makefile Vận Hành Chính

| Lệnh Makefile | Mô tả & Chức năng | Sử dụng khi nào? |
| :--- | :--- | :--- |
| **`make up`** | **Một-chạm toàn diện**: Kiểm tra Docker → Bật Tunnel Warp → Up Docker Compose → Chờ services Healthy → Pull Model Ollama → Ingest dữ liệu ban đầu. | Khi mới khởi chạy dự án lần đầu hoặc bắt đầu phiên làm việc. |
| **`make reindex`** | **Tái lập chỉ mục toàn bộ**: Xóa Qdrant collection, reset Redis tracking state GDrive, ingest lại toàn bộ Inbox local và kích hoạt phát lại CDC snapshot từ PostgreSQL. | Khi đổi Embedding model, đổi chiều vector, hoặc khôi phục dữ liệu hoàn toàn. |
| **`make down`** | Dừng và xóa các container (giữ nguyên Redis/Qdrant volume dữ liệu). | Khi kết thúc phiên làm việc mà vẫn muốn giữ dữ liệu vector. |
| **`make restart`** | Khởi động lại toàn bộ 10 container dịch vụ. | Khi muốn khởi động lại nhanh các dịch vụ. |
| **`make rebuild`** | Build lại Docker image và khởi động lại API & Workers (`api`, `ingest-worker`, `file-watcher`, `scheduler`). | Khi có thay đổi source code Python trong `src/`. |
| **`make clean`** | **CẢNH BÁO**: Dừng & xóa sạch container **KÈM VOLUMES** (Xóa sạch Qdrant, Redis, Ollama model). | Khi muốn làm sạch môi trường hoàn toàn về trạng thái ban đầu. |

### 1.2 Nhóm Lệnh Theo Dõi Log & Giám Sát Services

```bash
# Xem log toàn bộ stack (Ctrl-C để thoát)
make logs

# Xem log riêng từng thành phần
make logs-api            # Log API Server (FastAPI)
make logs-ingest-worker  # Log IngestWorker (Kafka per-file consumer)
make logs-watcher        # Log FileWatcher (Inotify file system detector)
make logs-scheduler      # Log Scheduler (GDrive streaming detector & RAG eval)
make logs-kafka          # Log Kafka Broker

# Xem trạng thái các container trong stack
make ps
```

### 1.3 Nhóm Lệnh Kiểm Thử & Đánh Giá Chất Lượng

```bash
# Chạy Unit Tests tự động (214+ test cases)
make test

# Chạy E2E Integration Tests (yêu cầu 'make up' trước - Docker services sống)
make test-integration

# Tự động format & fix lint code bằng ruff
make fmt
make lint

# Chạy 1 chu kỳ RAG Triad Evaluation và in kết quả chấm điểm LLM-judge
make eval
```

---

## 2. Cấu Hình Google Drive Rclone Connector (`./config/rclone.conf`)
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

## 3. Kịch Bản Demo Trực Tiếp & Các Test Cases (Live Demo Scenarios & Test Cases)

Phần này mô tả các kịch bản demo trực tiếp theo từng luồng nạp dữ liệu (**Upload**, **Google Drive**, **Supabase CDC**) và các tính năng tra cứu AI RAG.

---

### 🟢 KỊCH BẢN 1: Luồng Direct File Upload (Manual Upload Ingestion)

#### Case 1.1: Tải lên và Nạp tự động File mới qua HTTP API (`POST /ingest/upload`)
* **Thao tác**: Người dùng tải file tài liệu (PDF, DOCX, CSV, TXT) qua API:
  ```bash
  curl -X POST -F "files=@demo_doc.pdf" 'http://localhost:8000/ingest/upload?auto_run=true' | jq .
  ```
* **Hành vi hệ thống**:
  1. File được ghi trực tiếp vào thư mục đĩa **`data/inbox/manual/`** trên Host (`/app/data/inbox/manual` trong container).
  2. `fpt-api` phát sự kiện `FileIngestEvent` (path: `manual/demo_doc.pdf`) vào Kafka topic `document-file-events`.
  3. `IngestWorker` đọc file, bóc tách nội dung, chia chunk, gọi Ollama GPU tính toán embedding và lưu vào Qdrant collection `documents`.

#### Case 1.2: Chế độ Xem Trước không lưu DB (`dry_run=true`)
* **Thao tác**:
  ```bash
  curl -X POST -F "files=@demo_doc.pdf" 'http://localhost:8000/ingest/upload?dry_run=true' | jq .
  ```
* **Hành vi hệ thống**: API thực hiện parse văn bản, ước tính số lượng text chunks và vector preview mà **không phát sự kiện Kafka** và **không ghi vào Qdrant**.

#### Case 1.3: Thả file trực tiếp vào thư mục Local Watcher
* **Thao tác**: Copy hoặc thả file bất kỳ vào thư mục `data/inbox/` trên máy host.
* **Hành vi hệ thống**: `fpt-file-watcher` (Watchdog real-time) phát hiện sự kiện file và tự động phát `FileIngestEvent` vào Kafka để `IngestWorker` xử lý.

---

### 🔵 KỊCH BẢN 2: Luồng Google Drive Sync & Self-Healing (GDrive Ephemeral Ingestion)

#### Case 2.1: Thêm mới / Chỉnh sửa tệp trên Google Drive
* **Thao tác**: Đăng tải 1 file mới (ví dụ `Networking_Guide.pdf`) lên thư mục Google Drive được kết nối.
* **Hành vi hệ thống**:
  1. Trong vòng 20 giây, `fpt-scheduler` quét metadata `rclone lsjson`, băm MD5 và phát hiện file mới.
  2. Scheduler phát sự kiện `CREATED` / `MODIFIED` vào Kafka topic `document-file-events` kèm `job_id`.
  3. `IngestWorker` dùng `rclone copyto` tải **đúng 1 file đó** về thư mục tạm `/tmp/gdrive_temp/`, bóc tách text, tạo embedding GPU và **xóa ngay file tạm khỏi đĩa**.

#### Case 2.2: Xóa tệp trên Google Drive (Safe Orphan Vector Purging)
* **Thao tác**: Xóa tệp khỏi thư mục Google Drive.
* **Hành vi hệ thống**:
  1. Chu kỳ 20 giây tiếp theo, `fpt-scheduler` đối chiếu phát hiện tệp đã bị gỡ trên Drive nhưng vector vẫn còn trong Qdrant.
  2. Scheduler phát sự kiện `REMOVED` vào Kafka.
  3. `IngestWorker` thực hiện xóa sạch các điểm vector mồ côi tương ứng khỏi Qdrant collection.

#### Case 2.3: Theo dõi trạng thái từng File trong Job (Item-Level Tracking)
* **Thao tác**: Kiểm tra tiến độ và trạng thái xử lý từng file qua API `/jobs`:
  ```bash
  # Xem danh sách các Job đồng bộ
  curl -s http://localhost:8000/jobs | jq .

  # Xem chi tiết trạng thái từng file trong Job
  curl -s http://localhost:8000/jobs/<JOB_ID>/files | jq .
  ```
* **Hành vi hệ thống**: Trả về danh sách chi tiết các file cùng trạng thái chuẩn xác:
  - `queued`: Đang chờ trong Kafka Topic.
  - `processing`: Worker đang tải file tạm & gọi Ollama GPU embedding.
  - `processed`: Nạp thành công vào Qdrant DB.
  - `skipped`: Bỏ qua do không thay đổi MD5 hash.
  - `updated`: Đã cập nhật vector mới khi sửa nội dung.
  - `failed`: Lỗi parse/retries hết lượt (chuyển sang DLQ).

---

### 🟣 KỊCH BẢN 3: Luồng Supabase PostgreSQL Database CDC (Real-Time CDC & Denormalization)

#### Case 3.1: Thêm mới Sản phẩm (`INSERT INTO products`)
* **Thao tác**: Thực thi SQL trên Supabase Postgres:
  ```sql
  INSERT INTO public.products (id, category_id, name, slug, description, price, stock_quantity, is_active)
  VALUES (
    'a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11'::uuid,
    1,
    'Áo Sơ Mi Nam Oxford Premium',
    'ao-so-mi-oxford',
    'Chất liệu Cotton Oxford thoáng mát, phom dáng đẹp.',
    350000,
    20,
    true
  );
  ```
* **Hành vi hệ thống**:
  1. Debezium Server tự động capture WAL event và đẩy vào Kafka topic `supabase.public.products`.
  2. `IngestWorker` nhận event, lưu mapping `product_id -> name` vào Redis hash `b2c:products`.
  3. Sinh Point ID chuẩn UUIDv5, tạo embedding và upsert vector sản phẩm vào Qdrant.

#### Case 3.2: Thêm mới Đánh giá Sản phẩm (`INSERT INTO reviews` — Product Denormalization)
* **Thao tác**: Thực thi SQL tạo đánh giá cho sản phẩm trên:
  ```sql
  INSERT INTO public.reviews (id, product_id, rating, comment)
  VALUES (
    181,
    'a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11'::uuid,
    5,
    'Áo mặc rất mát, phom chuẩn đẹp!'
  );
  ```
* **Hành vi hệ thống**:
  1. Debezium phát event CDC vào Kafka topic `supabase.public.reviews`.
  2. `IngestWorker` tự động tra cứu tên sản phẩm từ Redis `b2c:products` (lấy ra `"Áo Sơ Mi Nam Oxford Premium"`).
  3. Denormalize tên sản phẩm vào nội dung văn bản embedding:
     `[ĐÁNH GIÁ SẢN PHẨM] Đánh giá cho sản phẩm 'Áo Sơ Mi Nam Oxford Premium': 5/5 sao ⭐...`
  4. Đưa cả `product_name` và `comment` vào Qdrant Payload và lưu điểm vector vào Qdrant.

#### Case 3.3: Ẩn Sản phẩm (`UPDATE products SET is_active = false`)
* **Thao tác**:
  ```sql
  UPDATE public.products
  SET is_active = false
  WHERE id = 'a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11'::uuid;
  ```
* **Hành vi hệ thống**: `IngestWorker` nhận CDC update `is_active=false` $\rightarrow$ tự động xóa điểm vector sản phẩm tương ứng khỏi Qdrant.

#### Case 3.4: Xóa bản ghi Database (`DELETE FROM products / reviews`)
* **Thao tác**:
  ```sql
  DELETE FROM public.reviews WHERE id = 181;
  ```
* **Hành vi hệ thống**: Debezium phát CDC Tombstone/Delete message $\rightarrow$ `IngestWorker` xóa sạch vector đánh giá khỏi Qdrant DB.

#### Case 3.5: Phục hồi toàn bộ dữ liệu Supabase khi Qdrant bị Reset (Initial Re-snapshot)
* **Thao tác**: Khi Qdrant bị xóa collection hoặc reset dữ liệu, kích hoạt re-snapshot Debezium:
  ```bash
  docker compose restart fpt-debezium
  ```
* **Hành vi hệ thống**: Debezium Server tự động thực hiện Initial Snapshot, quét lại toàn bộ các bảng Postgres `products`, `categories`, `policies`, `reviews` trên Supabase và đẩy lại sự kiện vào Kafka để `IngestWorker` tái tạo 100% Vector DB.

---

### 🟡 KỊCH BẢN 4: Hỏi Đáp RAG & Tra Cứu Dữ Liệu Tích Hợp (Hybrid Search & RAG Chat)

#### Case 4.1: Tra cứu ngữ nghĩa Dense & Hybrid Search (`GET /search`)
* **Thao tác**:
  ```bash
  curl -s -G 'http://localhost:8000/search' \
    --data-urlencode 'q=Áo sơ mi Oxford có mát không' \
    --data-urlencode 'top_k=3' | jq .
  ```
* **Hành vi hệ thống**: Hệ thống tìm kiếm vector trong Qdrant, trả về review/sản phẩm chứa đầy đủ tên sản phẩm denormalized và nội dung đánh giá.

#### Case 4.2: Hỏi đáp RAG Core có Citations & Token Usage (`POST /rag/ask`)
* **Thao tác**:
  ```bash
  curl -s -X POST http://localhost:8000/rag/ask \
    -H "Content-Type: application/json" \
    -d '{"question": "Khách hàng đánh giá thế nào về chất lượng Áo Sơ Mi Nam Oxford?"}' | jq .
  ```
* **Hành vi hệ thống**: LLM tổng hợp câu trả lời dựa trên context từ các vector review đã denormalize, kèm citation trích dẫn chi tiết.

#### Case 4.3: Chat hội thoại theo Session ID & Streaming SSE Typewriter
* **Thao tác**:
  ```bash
  # Chat có bộ nhớ hội thoại theo Session
  curl -s -X POST http://localhost:8000/rag/chat \
    -H "Content-Type: application/json" \
    -d '{"session_id": "demo-session-1", "question": "Sản phẩm này có những màu gì và chính sách đổi trả ra sao?"}' | jq .

  # Xem phản hồi phát luồng gõ chữ thời gian thực (SSE)
  curl -N -X POST http://localhost:8000/rag/stream \
    -H "Content-Type: application/json" \
    -d '{"question": "Tóm tắt ngắn gọn quy trình nạp dữ liệu CDC của hệ thống."}'
  ```

---

## 4. Khắc Phục Sự Cố Nhanh (Troubleshooting)

| Lỗi Thường Gặp | Nguyên Nhân | Cách Xử Lý |
| :--- | :--- | :--- |
| `libnvidia-ml.so.1: cannot open shared object file` | Chưa cấu hình GPU trong WSL 2 hoặc tắt GPU trên host | Thêm `gpuSupport=true` trong `~/.wslconfig` trên Windows và chạy lệnh `wsl --shutdown` rồi mở lại. |
| `No space left on device` hoặc Tràn ổ cứng | File tạm rclone chưa xóa sau crash | Kiểm tra thư mục `/tmp` trong container `fpt-ingest-worker`. Pipeline dùng khối `finally` đảm bảo 100% tự dọn dẹp file tạm. |
| `ERROR 42804: column id is of type uuid...` khi chạy SQL | Truyền nhầm kiểu số nguyên vào cột UUID của Supabase | Truyền chuỗi UUID chuẩn (ví dụ `'a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11'::uuid`) như trong hướng dẫn Kịch bản 3. |
| `Job status cứ running hoài` | Worker bị ngắt giữa chừng khi file đang processing | Kiểm tra log DLQ hoặc chờ TTL của khoá `job_files:{job_id}` và cờ `in_flight` giải phóng (1 giờ). |
| `404 Job not found` khi kiểm tra `/files` | Job ID bị nhập sai hoặc Redis bị reset | Chạy `curl http://localhost:8000/jobs` để xem danh sách ID hợp lệ. |
