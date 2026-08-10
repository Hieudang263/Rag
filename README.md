# Document Ingestion Pipeline with Monitoring

![FastAPI](https://img.shields.io/badge/FastAPI-005571?style=for-the-badge&logo=fastapi)
![Docker](https://img.shields.io/badge/Docker-2496ED?style=for-the-badge&logo=docker&logoColor=white)
![Qdrant](https://img.shields.io/badge/Qdrant-D3365C?style=for-the-badge&logo=qdrant&logoColor=white)
![Kafka](https://img.shields.io/badge/Kafka-231F20?style=for-the-badge&logo=apachekafka&logoColor=white)
![Redis](https://img.shields.io/badge/Redis-DC382D?style=for-the-badge&logo=redis&logoColor=white)
![Ollama](https://img.shields.io/badge/Ollama-000000?style=for-the-badge&logo=ollama&logoColor=white)
![Next.js](https://img.shields.io/badge/Next.js-000000?style=for-the-badge&logo=nextdotjs&logoColor=white)

## Tổng quan
Hệ thống nạp và truy vấn tài liệu (RAG) chạy hoàn toàn local thông qua Docker Compose. Hệ thống hỗ trợ nạp tài liệu từ **đa nguồn** (Thư mục local, Google Drive, S3, Email, Telegram) qua cơ chế Streaming dựa trên Apache Kafka. Các file được tự động đọc (TXT, MD, PDF, DOCX, Ảnh có OCR), cắt nhỏ, mã hoá vector qua Ollama và lưu vào Qdrant với hiệu suất cao.

## Mục lục
- [Tổng quan](#tổng-quan)
- [Giới thiệu & Kiến trúc](#giới-thiệu--kiến-trúc)
- [Trạng thái triển khai](#trạng-thái-triển-khai)
- [Yêu cầu hệ thống](#yêu-cầu-hệ-thống)
- [Cài đặt & Khởi động nhanh](#cài-đặt--khởi-động-nhanh)
- [Cấu trúc thư mục](#cấu-trúc-thư-mục)

---

## Giới thiệu & Kiến trúc

Hệ thống đã chuyển đổi hoàn toàn sang kiến trúc **Event-Driven Streaming với Kafka**, loại bỏ Celery để tăng khả năng xử lý song song và giảm thiểu tài nguyên.

```mermaid
flowchart TB
  subgraph sources["Các nguồn phát event"]
    direction TB
    sch["Scheduler (Đồng bộ đa nguồn định kỳ)"]
    det["GDrive/S3/Email/Telegram Detectors"]
    fw["FileWatcher (Theo dõi thư mục Inbox local)"]
    api["API: POST /ingest/run (Người dùng nạp thủ công)"]
  end

  sources -->|"Ghi sự kiện vào Kafka Topic"| topic

  topic(["Kafka: document-file-events"])

  topic --> worker["IngestWorker (Consumer lấy n file song song)"]

  worker -->|"1. Đọc nội dung & Bóc tách (Parser / OCR)"| tmp
  worker -->|"2. Chunking & Cắt chữ (có tracking UI)"| chunk
  worker -->|"3. Embedding (Ollama)"| embed
  worker -->|"4. Lưu trữ (Qdrant Upsert)"| qdrant[("Qdrant DB")]
  worker -->|"Cập nhật trạng thái Job"| jobstore[("Redis (Job Store)")]
```

### Điểm nổi bật trong kiến trúc

1. **Kafka-Native Per-File Streaming:** Mỗi file là một sự kiện (event) trên Kafka. Tiến trình `ingest-worker` tiêu thụ các file song song, đảm bảo không bao giờ bị quá tải RAM (OOM) kể cả khi quét thư mục có hàng vạn file.
2. **Theo dõi Đa Nguồn (Multi-source):** Hệ thống tích hợp các dịch vụ giám sát `file-watcher` (thư mục local), `GDriveChangeDetector` (stream từ Google Drive), S3, Telegram, Email. Hỗ trợ push notification (Webhook) hoặc polling thông minh.
3. **Song Song Hoá GPU (GPU Parallelism):** Tận dụng tối đa `OLLAMA_NUM_PARALLEL` để embed nhiều file cùng lúc trên GPU, gom batch hiệu quả.
4. **Smart Parser + OCR Fallback:** Tự động đọc file. Nếu PDF không có text (scan), hệ thống tự chuyển sang OCR. Tất cả text đều được chuẩn hóa Unicode (NFC) chuẩn Tiếng Việt.
5. **Deduplication Thông Minh (3 tầng):** Tránh nạp lại file trùng lặp qua kiểm tra: Checksum mạng -> Content Hash (tầng xử lý) -> Deterministic Point ID (tầng Qdrant).
6. **Frontend Dashboard:** Giao diện Next.js theo dõi thời gian thực các Job, quản lý kết nối nguồn dữ liệu và thực hiện tìm kiếm.

---

## Trạng thái triển khai

| Nhóm yêu cầu | Trạng thái | Ghi chú |
| --- | --- | --- |
| **A. Ingestion Đa Nguồn** | ✅ | Thư mục, GDrive, S3, Email, Telegram |
| **B. Streaming Pipeline** | ✅ | Xử lý song song qua Kafka & Redis |
| **C. Incremental + Dedup** | ✅ | 3 tầng chống trùng lặp, xóa file cũ khi cập nhật |
| **D. RAG & Retrieval** | ✅ | Hybrid Search (Dense + BM25), Rank Fusion |
| **E. Giao Diện (UI)** | ✅ | Dashboard Next.js, Open WebUI |
| **F. Operability** | ✅ | Cấu hình qua `.env`, có liveness/readiness checks |
| **G. Reliability** | ✅ | Tự phục hồi Kafka offset khi lỗi Qdrant/Ollama |

---

## Yêu cầu hệ thống

| Công cụ | Phiên bản | Ghi chú |
| --- | --- | --- |
| **Môi trường** | Linux / Windows (WSL2) | Bắt buộc chạy qua WSL2 trên Windows. |
| **Docker** | 20.x trở lên | Dùng Docker Engine hoặc Docker Desktop. |
| **RAM** | ≥ 4 GB | Khuyến nghị GPU NVIDIA để Ollama chạy mượt. |
| **Make** | Bất kỳ | Trình quản lý Makefile tự động hoá. |

---

## Cài đặt & Khởi động nhanh

Dự án sử dụng `Makefile` để đơn giản hoá việc khởi động.

### 1. Cấu hình môi trường

```bash
cp .env.example .env
```
*(File `.env` chứa các config như nguồn model AI, cấu hình Kafka, GDrive, v.v. Bạn có thể để mặc định để chạy thử).*

### 2. Khởi động toàn bộ Back-end & AI

```bash
make up
```
Lệnh này tự động:
1. Tạo thư mục `data/inbox`, `data/gdrive`, `data/s3`...
2. Khởi động Kafka, Redis, Qdrant, API, Ingest Worker, Scheduler, File Watcher.
3. Chờ các service "healthy".
4. Tự động kiểm tra và pull các model (`llama3.2`, `nomic-embed-text`) vào Ollama.

### 3. Khởi động giao diện (Frontend Dashboard)

Để sử dụng trang Dashboard theo dõi tiến trình và tìm kiếm tài liệu (viết bằng Next.js):
```bash
make dash-dev
```
Giao diện sẽ chạy tại `http://localhost:3001`.

*(Ngoài ra bạn có thể dùng Open WebUI bằng lệnh `make ui-up` ở cổng 3000).*

### 4. Quản lý dịch vụ (Makefile commands)

- `make logs`: Xem toàn bộ log.
- `make logs-ingest-worker`: Xem log của tiến trình xử lý file.
- `make down`: Tắt toàn bộ stack.
- `make clean`: Tắt và xóa SẠCH dữ liệu (Redis, Qdrant, Models).
- `make eval`: Chạy 1 chu kỳ chấm điểm RAG Triad.
- `make s3-up` / `make gdrive-tunnel-up`: Bật giả lập S3 hoặc GDrive Webhook.

---

## Cấu trúc thư mục

```text
.
├── data/
│   ├── inbox/           # File người dùng đưa vào thủ công
│   ├── gdrive/          # Dữ liệu từ Google Drive (nếu bật mirror mode)
│   ├── s3/              # Dữ liệu từ S3
│   ├── email/           # Dữ liệu từ thư điện tử
│   └── telegram/        # Dữ liệu từ tin nhắn Telegram
├── docs/                # Kiến trúc chi tiết, streaming, multi-source guides
├── scripts/             # File test tự động (e2e, health check)
├── src/
│   ├── app/             # API & Lõi xử lý (Python / FastAPI)
│   │   ├── api/         # Routes HTTP API (ingest, search, jobs)
│   │   ├── services/    # Logic bóc tách, embedding, RAG, phát hiện thay đổi
│   │   ├── workers/     # Các tiến trình ngầm (ingest_worker, file_watcher, scheduler)
│   │   └── core/        # Job Store (Redis), Kafka Producer, Ollama Client
│   └── frontend/        # Bảng điều khiển giao diện UI (Next.js)
├── tests/               # Unit & Integration tests
├── docker-compose.yml   # Khai báo các container
└── Makefile             # Tự động hóa các thao tác
```
