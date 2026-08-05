# Hướng dẫn chạy dự án & giới thiệu từng phần trong repo

> Tài liệu này viết dựa trên trạng thái **thật** của code hiện tại (`docker-compose.yml`, `Makefile`, `src/app/api/routes/*.py`) — kiến trúc đã chuyển hẳn sang **Kafka-native streaming** (không còn Celery). `README.md` và `docs/architecture.md` ở gốc repo vẫn còn vài chỗ mô tả kiến trúc Celery cũ, đọc tài liệu này để có bức tranh đúng với code.

## Mục lục
1. [Dự án này làm gì](#1-dự-án-này-làm-gì)
2. [Bản đồ thư mục — từng phần dùng để làm gì](#2-bản-đồ-thư-mục--từng-phần-dùng-để-làm-gì)
3. [Chuẩn bị trước khi chạy](#3-chuẩn-bị-trước-khi-chạy)
4. [Khởi động nhanh (one-shot)](#4-khởi-động-nhanh-one-shot)
5. [Hướng dẫn chạy từng chức năng](#5-hướng-dẫn-chạy-từng-chức-năng)
6. [Kiểm thử (test)](#6-kiểm-thử-test)
7. [Vận hành hằng ngày](#7-vận-hành-hằng-ngày)
8. [Xử lý sự cố nhanh](#8-xử-lý-sự-cố-nhanh)
9. [Tài liệu khác trong `docs/`](#9-tài-liệu-khác-trong-docs)

---

## 1. Dự án này làm gì

Một hệ thống **RAG (Retrieval-Augmented Generation) chạy local qua Docker Compose**: tự động nạp tài liệu từ nhiều nguồn (upload tay, thư mục local, Google Drive, S3, Telegram, Email), bóc tách văn bản (kể cả OCR ảnh/PDF scan), chia chunk, tạo embedding qua Ollama, lưu vào Qdrant, rồi cho phép tìm kiếm ngữ nghĩa (hybrid dense + BM25) và hỏi-đáp bằng LLM có trích dẫn nguồn, có bộ nhớ hội thoại, có streaming, và tự chấm điểm chất lượng RAG định kỳ.

Luồng ingest tổng quát (per-file streaming qua Kafka, KHÔNG phải batch Celery):

```
Nguồn file (upload / data/inbox / GDrive / S3 / Telegram / Email)
   → 1 sự kiện Kafka/file (topic document-file-events)
   → ingest-worker: parse (+OCR nếu cần) → chunk → embed (Ollama) → upsert (Qdrant)
   → job_store (Redis) cập nhật trạng thái từng file, /jobs/{id} theo dõi được
```

## 2. Bản đồ thư mục — từng phần dùng để làm gì

### Thư mục gốc
| Đường dẫn | Vai trò |
|---|---|
| `docker-compose.yml` | Định nghĩa toàn bộ stack chính: Qdrant, Ollama, Redis, Kafka, `api`, 3 worker (`ingest-worker`, `file-watcher`, `scheduler`), và cụm webhook/S3 tuỳ chọn (profiles `webhook`, `s3`). |
| `docker-compose.ui.yml` | Stack **tách biệt** cho Open WebUI (giao diện chat kiểu ChatGPT), gọi vào API chính qua cổng 8000 đã publish ra host. |
| `Dockerfile` | Build 2 giai đoạn: (1) build static export Next.js (`src/frontend`) → (2) image Python/FastAPI, nhúng luôn dashboard tĩnh vào `/app/static`. |
| `Makefile` | Toàn bộ lệnh vận hành một-chạm (`make up`, `make logs`, `make test`, `make s3-up`, `make gdrive-tunnel-up`...). Đọc kỹ mục 5–7 bên dưới. |
| `run_project.sh` | Wrapper gọi `make` cho ai chưa quen `make` (`./run_project.sh`, `./run_project.sh down`...). |
| `.env` / `.env.example` | Toàn bộ cấu hình runtime (model, chunk size, OCR, các connector nguồn dữ liệu, API key...). `.env` không commit git — copy từ `.env.example` rồi chỉnh. |
| `pyproject.toml` / `poetry.lock` | Quản lý dependency Python bằng Poetry. |
| `header_keywords.json` | Danh sách từ khoá nhận diện heading khi chunking (dùng bởi `heading_service`). |
| `check_imap.py`, `check_attach.py` | Script tay để debug nhanh kết nối IMAP / đính kèm email (không nằm trong luồng chính, dùng khi cần soi lỗi Email ingestion). |

### `data/` — nơi file "hạ cánh" để được ingest
| Thư mục | Ai ghi vào | Dùng cho |
|---|---|---|
| `data/inbox/` | Bạn (thủ công) hoặc `POST /ingest/upload` | Nguồn local — `file-watcher` theo dõi real-time (inotify) thư mục này. File upload qua API rơi vào `data/inbox/manual/`. |
| `data/gdrive/` | `scheduler` (rclone) | Bản mirror/tệp tạm tải về từ Google Drive. |
| `data/s3/` | worker khi cần | Vùng liên quan tới connector S3 (LocalStack). |
| `data/telegram/` | `webhook-receiver`/`scheduler` | Lưu vĩnh viễn file đính kèm nhận từ Telegram Bot. |
| `data/email/` | `scheduler` (IMAP) | Lưu vĩnh viễn file đính kèm nhận từ email IMAP IDLE. |

### `docs/` — tài liệu
Xem mục [9](#9-tài-liệu-khác-trong-docs) để biết tài liệu nào còn đúng, tài liệu nào đã cũ.

### `scripts/`
| File | Dùng để |
|---|---|
| `bootstrap.sh` | Kiểm tra môi trường (WSL2, Docker daemon, RAM) trước khi chạy lần đầu. |
| `setup_openwebui_pipe.py`, `setup_openwebui_tool.py` | Đăng ký pipe/tool cho Open WebUI gọi vào RAG API. |
| `sync_gdrive.py` | Đồng bộ tay Google Drive → `data/inbox` (không qua scheduler). |
| `test_*.sh`, `test_*.py` | Bộ script test E2E/hardening/health chạy tay bằng `bash`/`curl` (bổ sung cho `tests/` pytest). |

### `config/`
| File | Dùng để |
|---|---|
| `rclone.conf` | Cấu hình remote `gdrive:` cho rclone (Service Account, `scope=drive.readonly`). Cần tự tạo — xem mục 3. |
| `localstack-init/01-init.sh` | Script LocalStack tự chạy lúc container "ready": tạo bucket S3 + queue SQS + gắn Event Notification (mô phỏng S3 → SQS thật). |

### `src/app/` — backend FastAPI (Python)
| Thư mục | Vai trò |
|---|---|
| `main.py` | Khởi tạo FastAPI app, gắn middleware (`X-Request-ID`, metrics, CORS), mount router, mount dashboard tĩnh tại `/`, WebSocket `/ws/pipeline-status` cho dashboard realtime. |
| `api/routes/` | Toàn bộ endpoint REST — xem bảng đầy đủ ở mục 5. |
| `controllers/` | Logic nghiệp vụ tách khỏi tầng HTTP (vd `ingest_controller`, `search_controller`). |
| `services/` | Logic thuần: `parser_service`/`ocr_service` (bóc chữ + OCR), `chunking_service`, `embedding_service`, `retriever.py`/`rank_fusion.py`/`sparse_encoder.py` (hybrid search), `reranker.py`, `rag_service.py`/`multi_query_service.py`/`memory_service.py` (RAG + hội thoại), `gdrive_service.py`/`gdrive_change_detector.py`/`gdrive_watch_service.py` (3 cơ chế Drive), `email_watch_service.py`, `telegram_watch_service.py`, `s3_watch_service.py`, `evaluation.py` (RAG Triad). |
| `workers/` | **4 tiến trình độc lập, mỗi cái 1 container**, không phải Celery: `file_watcher.py` (inotify local), `ingest_worker.py` (consumer Kafka, xử lý per-file), `scheduler.py` (vòng lặp định kỳ: GDrive sync/webhook renew, RAG eval), `webhook_receiver.py` (ASGI tối giản, chỉ nhận webhook GDrive/Telegram), `tunnel_registrar.py` (tự dò URL Cloudflare Tunnel). |
| `clients/` | Client hạ tầng: `qdrant_client.py`, `kafka_client.py`. |
| `core/` | Singleton dùng chung: `config.py` (đọc toàn bộ `.env`), `ollama_client.py`, `http_client.py`, `job_store.py` (trạng thái job trên Redis), `logging.py`. |
| `schemas/` | Pydantic models, gồm `streaming.py` (`FileIngestEvent`/`ChangeType` — schema chung cho MỌI nguồn ingest). |
| `middleware/` | `request_id` (gắn `X-Request-ID`), `metrics_middleware`. |
| `tasks/` | Chỉ còn `evaluation.py` (RAG Triad, gọi trực tiếp từ `scheduler`, không qua Celery). |

### `src/frontend/` — Dashboard giám sát (Next.js, static export)
| File/thư mục | Vai trò |
|---|---|
| `src/app/page.tsx` | Trang dashboard chính. |
| `src/components/PipelineFlow.tsx`, `PipelineChart.tsx` | Trực quan hoá luồng ingest/pipeline. |
| `src/components/JobTracker.tsx` | Theo dõi job đang chạy (poll `/jobs`). |
| `src/components/InboxFileManager.tsx` | Quản lý file trong `data/inbox` qua API (`/ingest/files`, xoá cần admin password). |
| `src/components/RealtimeTable.tsx`, `SourceLogRow.tsx` | Bảng log realtime theo từng nguồn (nhận qua WebSocket `/ws/pipeline-status`). |
| `src/hooks/usePipelineStream.ts` | Hook kết nối WebSocket lấy cập nhật pipeline theo thời gian thực. |
| Build ra sao? | `Dockerfile` build static export (`npm run build`) và nhúng thẳng vào image API tại `/app/static` — dashboard được serve tại `http://localhost:8000/` khi chạy `docker compose up`, KHÔNG cần container Node riêng ở production. |

### `tests/` — pytest (200+ test)
Unit test cho từng service (`test_chunking_service.py`, `test_ocr_service.py`, `test_reranker.py`...), test controller/route (`test_api_jobs.py`, `test_search_controller.py`, `test_chat_api.py`...), và test "hệ thống" mô phỏng E2E bằng `TestClient` + `fakeredis` (`test_system_health.py`, `test_system_ingest_and_retry.py`, `test_system_rag_cli.py`, `test_system_search.py`).

---

## 3. Chuẩn bị trước khi chạy

1. **Docker Desktop** (Windows: bật WSL2 Integration) hoặc Docker Engine trên Linux, RAM trống ≥ 3GB (khuyến nghị ≥ 8GB nếu chạy đủ cụm webhook/S3).
2. **GPU NVIDIA** (khuyến nghị, không bắt buộc): tăng tốc Ollama. Nếu không có GPU, xoá khối `deploy.resources.reservations.devices` của service `ollama` trong `docker-compose.yml` để chạy CPU.
3. Tạo file cấu hình:
   ```bash
   cp .env.example .env
   ```
   Các biến **bắt buộc phải điền tay nếu muốn dùng tính năng tương ứng** (để trống thì tính năng đó tự tắt/không hoạt động, phần còn lại của hệ thống vẫn chạy bình thường):
   - `OPENAI_COMPAT_API_KEY` — bắt buộc nếu muốn dùng API tương thích OpenAI / Open WebUI (để trống = mọi request `/v1/*` bị từ chối).
   - `COHERE_API_KEY` — chỉ cần nếu `RERANKER_TYPE=cohere` (mặc định trong `.env.example`). Đổi sang `RERANKER_TYPE=onnx` nếu không có key (chạy local, không cần Internet).
   - `TELEGRAM_BOT_TOKEN` — cần nếu dùng ingestion qua Telegram.
   - `EMAIL_IMAP_USERNAME` / `EMAIL_IMAP_APP_PASSWORD` — cần nếu dùng ingestion qua Email.
   - `GDRIVE_ENABLED=true` + `config/rclone.conf` (Service Account JSON) — cần nếu dùng Google Drive. **Repo hiện KHÔNG có sẵn file Service Account** (`capable-pixel-...json` được mount trong `docker-compose.yml` nhưng không tồn tại) — nếu không cấu hình, đặt `GDRIVE_ENABLED=false` để tránh worker lỗi khi khởi động.
   - `S3_ENABLED=true` — chỉ cần khi muốn demo qua LocalStack (`make s3-up`), không cần tài khoản AWS thật.
   > Không viết comment cùng dòng với biến rỗng trong `.env` (vd `TOKEN=  # ghi chú`) — `docker-compose env_file` sẽ lấy nguyên phần comment làm giá trị biến. Biến rỗng thì để dòng comment riêng phía trên.

---

## 4. Khởi động nhanh (one-shot)

```bash
make up
```
Lệnh này tự: kiểm tra Docker → build & khởi động toàn bộ stack (bao gồm cả cụm `webhook` + `s3` vì `Makefile` mặc định bật 2 profile này) → chờ Qdrant/Ollama/Kafka/API healthy → pull model Ollama còn thiếu (`qwen2.5:3b-instruct` + `nomic-embed-text`, mặc định) → ingest sẵn các file có trong `data/inbox/`.

Xong, kiểm tra:
```bash
curl http://localhost:8000/ready
```
Mở dashboard: **http://localhost:8000/**
Xem tài liệu API tự sinh (Swagger UI): **http://localhost:8000/docs**

Không có `make`? Dùng `./run_project.sh` (gọi `make` giúp bạn), hoặc chạy tay `docker compose --profile webhook --profile s3 up -d --build` rồi tự pull model.

---

## 5. Hướng dẫn chạy từng chức năng

### 5.1 Nạp tài liệu thủ công (Local Upload)
Định dạng hỗ trợ: `.txt`, `.md`, `.pdf` (text layer, fallback OCR nếu scan), `.docx` (kể cả bảng), ảnh `.png/.jpg/.jpeg/.tiff/.bmp` (OCR).

```bash
# Cách 1 — Upload qua API, tự động ingest
curl -X POST -F "files=@your-document.pdf" 'http://localhost:8000/ingest/upload?auto_run=true'

# Xem trước không ghi DB (dry-run, ước tính số chunk)
curl -X POST -F "files=@your-document.pdf" 'http://localhost:8000/ingest/upload?dry_run=true'

# Cách 2 — Thả file thẳng vào thư mục theo dõi (file-watcher tự bắt trong ~2s)
cp your-document.pdf data/inbox/manual/

# Kích hoạt ingest thủ công toàn bộ data/inbox (khi cần chạy lại đồng loạt)
curl -X POST http://localhost:8000/ingest/run

# Xem trước nội dung parse ra (không gọi Ollama/Qdrant) — mọi định dạng, kể cả OCR
curl -s 'http://localhost:8000/ingest/preview'                      # liệt kê tất cả file
curl -s 'http://localhost:8000/ingest/preview?source=<tên_file>'    # đọc plain text 1 file
```
Tinh chỉnh chất lượng OCR qua `.env` (không cần rebuild, chỉ cần `docker compose up -d`): `OCR_ENABLED`, `OCR_LANGUAGES`, `OCR_DPI`, `OCR_PREPROCESS`, `OCR_BINARIZE`, `OCR_PSM`.

### 5.2 Đồng bộ Google Drive
Yêu cầu `GDRIVE_ENABLED=true` + `config/rclone.conf` có Service Account hợp lệ.
- **Chế độ Mirror** (`GDRIVE_STREAM_MODE=false`): tải toàn bộ nội dung về `data/inbox/gdrive/`, `file-watcher` tự bắt tiếp.
- **Chế độ Stream** (`GDRIVE_STREAM_MODE=true`, mặc định): chỉ `rclone lsjson` lấy metadata, diff bằng Redis, tải-tạm từng file thay đổi rồi xoá ngay — tiết kiệm băng thông/đĩa, chu kỳ có thể để rất thấp (`GDRIVE_SYNC_INTERVAL_SECONDS=20`).
- **Real-time thật (push notification)**, thay vì chờ chu kỳ poll:
  ```bash
  make gdrive-tunnel-up      # bật webhook-receiver + Cloudflare Tunnel + tunnel-registrar
  make gdrive-tunnel-url     # xem URL public hiện tại (chỉ để debug, không cần dán tay)
  make logs-tunnel           # xem log cả cụm
  make gdrive-tunnel-down    # tắt, quay về poll thuần
  ```
- Reset trạng thái theo dõi (dùng khi cần ingest lại từ đầu): `curl -X POST http://localhost:8000/ingest/gdrive/reset-state`.
- Đồng bộ tay không qua scheduler: `poetry run python scripts/sync_gdrive.py <FOLDER_ID>` hoặc `make sync-gdrive FOLDER_ID=xxx`.

### 5.3 Nạp từ Amazon S3 (mô phỏng bằng LocalStack — không cần tài khoản AWS)
```bash
make s3-up                                   # bật LocalStack + rebuild scheduler/ingest-worker
make s3-seed FILE=data/inbox/sample_en.txt   # upload 1 file mẫu vào bucket → kích hoạt ingest real-time
make logs-s3                                 # xem log LocalStack + scheduler (SQS long-poll) + ingest-worker
make s3-down                                 # tắt LocalStack
```
Cơ chế: S3 Event Notification → SQS → `scheduler` long-poll SQS (không polling định kỳ tốn tài nguyên).

### 5.4 Nạp từ Telegram Bot
Cần `TELEGRAM_BOT_TOKEN` (tạo qua `@BotFather`) và cụm webhook đang chạy (`make gdrive-tunnel-up` — tái dùng chung hạ tầng tunnel). Gửi file cho bot → nhận qua `POST /webhooks/telegram` → lưu vào `data/telegram/` → ingest tự động.

### 5.5 Nạp từ Email (IMAP IDLE, real-time — không cron)
Cần `EMAIL_IMAP_HOST/USERNAME/APP_PASSWORD` trong `.env` (dùng App Password, không dùng mật khẩu chính). Gửi mail có từ khoá `EMAIL_SUBJECT_MARKER` (mặc định `INGEST`) trong tiêu đề kèm file đính kèm → `scheduler` bắt qua IMAP IDLE → lưu `data/email/` → ingest. Tiêu đề `INGEST DELETE <tên_file>` sẽ xoá tài liệu đó khỏi Qdrant + đĩa.

### 5.6 Theo dõi Job / trạng thái ingest
```bash
curl -s http://localhost:8000/jobs | jq .                    # danh sách job
curl -s http://localhost:8000/jobs/<job_id> | jq .            # chi tiết 1 job
curl -s http://localhost:8000/jobs/<job_id>/files | jq .      # trạng thái từng file (queued/processing/processed/skipped/updated/failed)
curl -X POST http://localhost:8000/jobs/<job_id>/retry        # chạy lại các file lỗi trong job
```

### 5.7 Tìm kiếm & Hỏi-đáp RAG
```bash
# Tìm kiếm ngữ nghĩa (hybrid dense + BM25, RRF fusion)
curl -s -G 'http://localhost:8000/search' --data-urlencode 'q=câu hỏi của bạn' --data-urlencode 'top_k=3' | jq .

# Hỏi-đáp RAG một lượt, có citation + token usage
curl -s -X POST http://localhost:8000/rag/ask \
  -H "Content-Type: application/json" -d '{"question": "..."}' | jq .

# Chat có nhớ hội thoại theo session (sliding window Redis, TTL 30 phút)
curl -s -X POST http://localhost:8000/rag/chat \
  -H "Content-Type: application/json" -d '{"session_id": "demo-1", "question": "..."}' | jq .

# Streaming trả lời kiểu gõ chữ (SSE)
curl -N -X POST http://localhost:8000/rag/stream \
  -H "Content-Type: application/json" -d '{"question": "..."}'

# Xem/xoá trace các lượt RAG gần nhất (dùng cho debug + nguồn mẫu cho eval)
curl -s http://localhost:8000/rag/traces | jq .
curl -X DELETE http://localhost:8000/rag/traces
```
`RAG_MIN_SCORE`/`RAG_MIN_RERANK_SCORE` trong `.env` là ngưỡng guardrail — điểm thấp hơn sẽ trả "không tìm thấy thông tin" thay vì bịa (hallucination).

### 5.8 API tương thích OpenAI (dùng cho Open WebUI hoặc client OpenAI bất kỳ)
Yêu cầu `OPENAI_COMPAT_API_KEY` đã set trong `.env` (Bearer token bắt buộc, mặc định từ chối mọi request nếu rỗng).
```bash
curl http://localhost:8000/v1/models -H "Authorization: Bearer $OPENAI_COMPAT_API_KEY"
curl -X POST http://localhost:8000/v1/chat/completions \
  -H "Authorization: Bearer $OPENAI_COMPAT_API_KEY" -H "Content-Type: application/json" \
  -d '{"model":"rag","messages":[{"role":"user","content":"..."}]}'
```
Bật giao diện chat Open WebUI (stack tách biệt, gọi vào API chính qua cổng 8000):
```bash
make ui-up      # → http://localhost:3000
make logs-ui
make ui-down
```

### 5.9 Dashboard giám sát (Next.js)
- **Production**: đã build sẵn và nhúng vào image API — mở thẳng **http://localhost:8000/** sau `make up`.
- **Dev (hot-reload)**, dùng khi đang sửa `src/frontend`:
  ```bash
  make dash-dev   # → http://localhost:3001 (cần 'make up' trước để API 8000 có sẵn cho WebSocket/fetch)
  ```
- Build thử static export (không cần Docker build full image):
  ```bash
  make dash-build   # ra src/frontend/out
  ```

### 5.10 Đánh giá chất lượng RAG (RAG Triad Evaluation)
`scheduler` tự chấm điểm định kỳ (`EVAL_ENABLED=true`, mỗi `EVAL_INTERVAL_SECONDS`, mặc định 900s) bằng LLM-judge trên mẫu các lượt RAG gần nhất. Chạy tay ngay lập tức:
```bash
make eval                                              # chạy 1 chu kỳ + in kết quả
curl -s http://localhost:8000/eval/rag-triad/latest    # xem kết quả gần nhất
curl -X POST http://localhost:8000/eval/rag-triad/run  # trigger thủ công qua API
```

### 5.11 Health & Metrics
```bash
curl http://localhost:8000/health            # liveness
curl http://localhost:8000/health/detailed   # chi tiết từng dependency
curl http://localhost:8000/ready             # readiness (Qdrant + Ollama + model đã pull chưa)
curl http://localhost:8000/metrics/basic     # số liệu vận hành cơ bản
```

### 5.12 Quản trị file (qua dashboard hoặc API)
```bash
curl -s http://localhost:8000/ingest/files | jq .        # liệt kê file trong data/inbox
curl -X POST http://localhost:8000/ingest/verify-admin -d '{"password":"..."}'  # xác thực trước khi xoá (ADMIN_PASSWORD trong .env)
curl -X DELETE http://localhost:8000/ingest/files -d '{"source":"manual/x.pdf","password":"..."}'
```

---

## 6. Kiểm thử (test)

```bash
make test               # unit test (poetry run pytest tests/ -q) — nhanh, không cần service sống
make test-integration   # test tích hợp, CẦN 'make up' trước (API/Redis/Ollama đang chạy)
make lint               # ruff check
make fmt                # ruff format + fix
```
Script E2E/hardening chạy tay (cần stack đang sống):
```bash
bash scripts/test_e2e_async.sh        # ingest → Kafka → Qdrant → RAG, full round-trip
bash scripts/test_stream_ingest_e2e.sh
bash scripts/test_hardening_e2e.sh    # network drop / fail-fast
bash scripts/test_incremental_e2e.sh  # incremental + dedup
bash scripts/test_health.sh
bash scripts/test_ingest.sh
bash scripts/test_rag.sh
```

---

## 7. Vận hành hằng ngày

```bash
make ps                     # trạng thái container
make logs                   # log toàn stack
make logs-api / logs-ingest-worker / logs-watcher / logs-scheduler / logs-kafka
make restart                # khởi động lại toàn bộ
make rebuild                # build lại image + restart api/ingest-worker/file-watcher/scheduler (sau khi sửa code)
make reindex                # xoá Qdrant collection + reset state GDrive + ingest lại từ đầu (đổi model/vector size thì dùng lệnh này)
make down                   # dừng, giữ volume dữ liệu
make clean                  # ⚠️ dừng + XOÁ SẠCH volume (Qdrant/Redis/model Ollama) — hỏi xác nhận trước khi xoá
make shell-api               # mở shell trong container API để debug
```

---

## 8. Xử lý sự cố nhanh

| Triệu chứng | Nguyên nhân thường gặp | Cách xử lý |
|---|---|---|
| `POST /ingest/run` trả `409 Conflict` | Đang có job khác giữ lock trên `data/inbox` | Đợi job hiện tại xong, hoặc xem `GET /jobs` để biết job nào đang chạy. |
| GDrive/Telegram/Email không ingest | Chưa set token/credential tương ứng, hoặc `*_ENABLED=false` | Kiểm tra `.env`, xem `docker compose logs scheduler`. |
| Container `ollama` không lên / lỗi `libnvidia-ml.so` | GPU chưa cấu hình trong WSL2 | Thêm `gpuSupport=true` vào `~/.wslconfig` (Windows), `wsl --shutdown` rồi mở lại — hoặc bỏ khối `deploy.devices` trong compose để chạy CPU. |
| `/v1/*` trả 401/403 | `OPENAI_COMPAT_API_KEY` rỗng trong `.env` | Set giá trị (vd `openssl rand -hex 32`), `docker compose up -d` lại (không cần build). |
| Sửa code trong `src/app` mà không thấy đổi khi gọi API | Quên rebuild image sau khi đổi dependency, hoặc container chưa restart | `make rebuild` (bind-mount `./src/app:/app/app` nên đa số thay đổi code Python áp dụng ngay không cần rebuild — chỉ cần rebuild khi đổi `pyproject.toml`/Dockerfile). |
| Biến `.env` có giá trị rỗng bị "dính" comment | `env_file` không strip comment cùng dòng khi vế phải rỗng | Đưa comment lên dòng riêng phía trên biến rỗng. |
| Dashboard 404 khi build lại image | Bind-mount `./src/app:/app/app` đè mất `static/` nếu đặt sai chỗ | Static nằm ở `/app/static` (ngoài `/app/app`) — không cần sửa gì nếu dùng đúng `Dockerfile`/`docker-compose.yml` sẵn có. |

---

## 9. Tài liệu khác trong `docs/`

| File | Còn đúng với code không? | Ghi chú |
|---|---|---|
| `docs/codebase_context.md` | ✅ Đúng nhất — mô tả chi tiết kiến trúc Kafka-native hiện tại, từng cơ chế (lock, OCR fallback, GDrive 3 chế độ, reranker...). | Đọc file này nếu cần hiểu sâu cơ chế bên trong. |
| `docs/setup_and_demo_guide.md` | ✅ Đúng, chi tiết setup GPU WSL2 + kịch bản demo từng luồng. | Trùng lặp một phần với tài liệu này, tập trung hơn vào demo. |
| `docs/streaming_pipeline_architecture.md`, `docs/multi_source_ingestion_guide.md`, `docs/ingestion_pipeline.md`, `docs/rag_pipeline.md` | Tài liệu chuyên sâu theo từng mảng (kiến trúc streaming, đa nguồn, pipeline ingest, pipeline RAG). | Đọc khi cần đào sâu 1 mảng cụ thể. |
| `docs/OPENWEBUI_AND_RAG_MONITORING_GUIDE.md` | Hướng dẫn tích hợp Open WebUI + giám sát RAG. | |
| `docs/demo_guide.md`, `docs/demo_script_khach_hang.md`, `docs/overview_va_luong_demo.md` | Kịch bản demo cho khách hàng/giảng viên. | |
| `README.md` (gốc repo) | ⚠️ **Cũ** — vẫn mô tả kiến trúc Celery, bảng "Trạng thái triển khai" nói chưa có `/search`/`/rag/ask` dù thực tế **đã có** đầy đủ. | Nên xem tài liệu này hoặc `docs/codebase_context.md` thay vì tin theo README khi có mâu thuẫn. |
| `docs/architecture.md` (chưa commit) | ⚠️ **Cũ** — sơ đồ vẫn vẽ theo luồng Celery (`celery_app`, `tasks/ingest`) đã bị xoá khỏi code. | Cần vẽ lại theo kiến trúc `workers/` (file-watcher/ingest-worker/scheduler) nếu muốn cập nhật. |
