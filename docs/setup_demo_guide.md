

# --- Source: HUONG_DAN_CHAY_DU_AN.md ---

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


# --- Source: setup_and_demo_guide.md ---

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
| **`make up`** | **Một-chạm toàn diện**: Kiểm tra Docker → Up Docker Compose → Chờ services Healthy → Pull Model Ollama → Ingest dữ liệu ban đầu. | Khi mới khởi chạy dự án lần đầu hoặc bắt đầu phiên làm việc. |
| **`make reindex`** | **Tái lập chỉ mục toàn bộ**: Xóa Qdrant collection, reset Redis tracking state GDrive, ingest lại toàn bộ Inbox local. | Khi đổi Embedding model, đổi chiều vector, hoặc khôi phục dữ liệu hoàn toàn. |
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

Phần này mô tả các kịch bản demo trực tiếp theo từng luồng nạp dữ liệu (**Upload**, **Google Drive**) và các tính năng tra cứu AI RAG.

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

### 🟡 KỊCH BẢN 3: Hỏi Đáp RAG & Tra Cứu Dữ Liệu Tích Hợp (Hybrid Search & RAG Chat)

#### Case 3.1: Tra cứu ngữ nghĩa Dense & Hybrid Search (`GET /search`)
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
    -d '{"question": "Tóm tắt ngắn gọn quy trình nạp dữ liệu từ Google Drive của hệ thống."}'
  ```

---

## 4. Khắc Phục Sự Cố Nhanh (Troubleshooting)

| Lỗi Thường Gặp | Nguyên Nhân | Cách Xử Lý |
| :--- | :--- | :--- |
| `libnvidia-ml.so.1: cannot open shared object file` | Chưa cấu hình GPU trong WSL 2 hoặc tắt GPU trên host | Thêm `gpuSupport=true` trong `~/.wslconfig` trên Windows và chạy lệnh `wsl --shutdown` rồi mở lại. |
| `No space left on device` hoặc Tràn ổ cứng | File tạm rclone chưa xóa sau crash | Kiểm tra thư mục `/tmp` trong container `fpt-ingest-worker`. Pipeline dùng khối `finally` đảm bảo 100% tự dọn dẹp file tạm. |
| `Job status cứ running hoài` | Worker bị ngắt giữa chừng khi file đang processing | Kiểm tra log DLQ hoặc chờ TTL của khoá `job_files:{job_id}` và cờ `in_flight` giải phóng (1 giờ). |
| `404 Job not found` khi kiểm tra `/files` | Job ID bị nhập sai hoặc Redis bị reset | Chạy `curl http://localhost:8000/jobs` để xem danh sách ID hợp lệ. |


# --- Source: demo_script_khach_hang.md ---

# 🎤 Script Thuyết Trình Demo — Dành Cho Khách Hàng

> **Mục tiêu buổi demo:** Cho khách hàng (không chuyên kỹ thuật) một cái nhìn toàn cảnh về hệ thống — nó **giải quyết vấn đề gì**, **các thành phần lắp ghép ra sao**, và **công nghệ nào đứng sau, để làm gì**.
>
> **Thời lượng gợi ý:** 15–20 phút. Phần chữ *in nghiêng* là lời thoại mẫu để nói ra miệng; phần khung lệnh là thao tác bấm trực tiếp trên màn hình.
>
> **Chuẩn bị trước khi khách vào phòng:** đã chạy `docker compose up --build -d` và đợi tất cả service "healthy" (~1–2 phút). Đừng để khách ngồi chờ khởi động.

---

## 🗺️ Bản đồ buổi demo (đọc cho người dẫn)

| Phần | Nội dung | Thời lượng |
|------|----------|-----------|
| 1 | Câu chuyện: hệ thống này để làm gì | 2 phút |
| 2 | Toàn cảnh kiến trúc (1 sơ đồ) | 3 phút |
| 3 | Techstack — dùng gì, để làm gì | 3 phút |
| 4 | Demo trực tiếp: Nạp → Theo dõi → Tìm kiếm | 7 phút |
| 5 | Điểm nhấn "tin cậy doanh nghiệp" | 3 phút |
| 6 | Chốt & Q&A | 2 phút |

---

## 1. Mở đầu — "Chúng tôi giải quyết bài toán gì?" (2 phút)

> *"Kính chào anh/chị. Hôm nay chúng tôi sẽ giới thiệu một hệ thống giúp doanh nghiệp biến **kho tài liệu lộn xộn** — hợp đồng PDF, báo cáo Word, file Excel, ảnh scan — thành một **bộ não tìm kiếm thông minh**. Thay vì nhân viên phải mở từng file để tìm thông tin, họ chỉ cần gõ một câu hỏi bằng tiếng Việt, hệ thống trả về đúng đoạn văn bản liên quan nhất trong vài giây."*

> *"Đây là nền tảng cho các ứng dụng Hỏi–Đáp bằng AI (mà giới công nghệ gọi là RAG). Nhưng hôm nay chúng tôi tập trung vào phần **quan trọng và khó nhất**: làm sao đưa tài liệu vào hệ thống một cách **sạch, nhanh, và không bao giờ thất lạc dữ liệu**."*

**Thông điệp cần khách nhớ:** *Rác vào → rác ra.* Chất lượng tìm kiếm phụ thuộc hoàn toàn vào khâu nạp dữ liệu — và đó chính là thứ chúng tôi làm tốt.

---

## 2. Toàn cảnh kiến trúc — 1 sơ đồ duy nhất (3 phút)

> *"Trước khi xem chạy thật, anh/chị hãy hình dung hệ thống như một **nhà máy xử lý tài liệu** gồm các trạm nối tiếp nhau."*

```
                        ┌──────────────────────────────────────────────┐
   Người dùng           │            HỆ THỐNG (chạy bằng Docker)         │
   gửi yêu cầu          │                                              │
       │                │   ┌─────────┐        ┌──────────────────┐    │
       ▼                │   │ FastAPI │  đẩy   │  Redis            │    │
  "Nạp tài liệu"  ─────────▶│ (Cổng   │ ─việc─▶│ (Hàng đợi công    │    │
  "Tìm kiếm"            │   │  tiếp   │        │  việc + bộ nhớ     │    │
       ▲                │   │  nhận)  │◀─tra───│  trạng thái)       │    │
       │                │   └─────────┘  cứu   └───────┬──────────┘    │
       │                │        ▲                     │ lấy việc       │
   Kết quả              │        │                     ▼                │
   trả về               │        │             ┌──────────────────┐    │
                        │        │             │ Celery Worker     │    │
                        │        │             │ (Công nhân xử lý  │    │
                        │        │             │  chạy nền)        │    │
                        │        │             └───────┬──────────┘    │
                        │        │      Đọc→Cắt→Vector  │               │
                        │        │                     ▼                │
                        │   ┌─────────┐         ┌──────────────┐        │
                        │   │ Ollama  │◀────────│   Qdrant     │        │
                        │   │ (Máy    │ tạo     │ (Kho vector  │        │
                        │   │  AI hóa │ vector  │  = trí nhớ)  │        │
                        │   │  chữ)   │         └──────────────┘        │
                        │   └─────────┘                                │
                        │                                              │
                        │   ┌──────────────────────────────────────┐  │
                        │   │ Flower — Màn hình giám sát công việc   │  │
                        │   └──────────────────────────────────────┘  │
                        └──────────────────────────────────────────────┘
```

> *"Điểm mấu chốt ở đây là chúng tôi tách phần **tiếp nhận yêu cầu** (FastAPI) ra khỏi phần **làm việc nặng** (Celery Worker). Vì sao? Vì nạp 200 file có thể mất vài phút. Nếu bắt người dùng ngồi chờ màn hình quay quay thì rất tệ. Thay vào đó, hệ thống trả lời **'Đã nhận, đang xử lý'** ngay lập tức — dưới nửa giây — rồi công nhân chạy nền âm thầm làm tiếp."*

**Cách nói ẩn dụ cho khách không chuyên:**
- **FastAPI** = *Lễ tân* — tiếp nhận yêu cầu, trả lời nhanh, không tự tay làm việc nặng.
- **Redis** = *Bảng phân công + sổ theo dõi* — ghi lại "có việc gì cần làm" và "việc đó đang tới đâu".
- **Celery Worker** = *Công nhân* — nhận việc từ bảng phân công rồi xử lý từng file.
- **Ollama** = *Bộ não AI* — đọc hiểu chữ và chuyển thành "toạ độ ý nghĩa" (vector).
- **Qdrant** = *Trí nhớ dài hạn* — lưu các toạ độ đó để sau này tìm lại theo ý nghĩa.
- **Flower** = *Camera giám sát* — cho quản lý nhìn thấy mọi việc đang chạy.

---

## 3. Techstack — Dùng gì, để làm gì (3 phút)

> *"Chúng tôi chọn các công nghệ đã được kiểm chứng trong ngành, đều là mã nguồn mở, không phụ thuộc nhà cung cấp nước ngoài, và chạy được ngay trên máy chủ nội bộ của doanh nghiệp — dữ liệu không rời khỏi công ty."*

| Công nghệ | Vai trò trong hệ thống | Tại sao chọn (lợi ích cho khách) |
|-----------|------------------------|----------------------------------|
| **Docker Compose** | Đóng gói toàn bộ hệ thống | *"Một lệnh chạy tất cả."* Cài đặt trong 2 phút, chạy giống hệt nhau trên mọi máy — không còn cảnh "máy tôi chạy được, máy anh thì không". |
| **FastAPI** (Python) | Cổng tiếp nhận yêu cầu (API) | Nhanh, có sẵn tài liệu tương tác. Trả kết quả dưới 0,5 giây kể cả khi việc nặng còn đang chạy nền. |
| **Redis** | Hàng đợi công việc + lưu trạng thái | Cực nhanh, ổn định. Ghi nhớ tiến độ từng job và tự xoá sau 24 giờ để không phình bộ nhớ. |
| **Celery** | Xử lý bất đồng bộ, chạy nền | Chia nhỏ việc và xử lý song song nhiều file. Có cơ chế chống mất việc khi máy gặp sự cố. |
| **Ollama** | Máy AI biến chữ thành vector | Chạy AI **ngay tại chỗ**, không gửi dữ liệu ra ngoài — an toàn cho tài liệu mật. |
| **Qdrant** | Cơ sở dữ liệu vector | Tìm kiếm theo **ý nghĩa** chứ không chỉ theo từ khoá. Tìm "chính sách nghỉ phép" ra cả đoạn nói về "ngày phép năm". |
| **pypdf + python-docx** | Đọc file PDF & Word | Thư viện hiện đại, được bảo trì tốt (chúng tôi tránh các thư viện cũ đã ngừng hỗ trợ). |
| **Tesseract (OCR)** | Đọc chữ từ ảnh & bản scan | Bản hợp đồng chụp bằng điện thoại vẫn đọc được — hỗ trợ cả tiếng Việt lẫn tiếng Anh. |
| **Flower** | Bảng điều khiển giám sát | Quản lý nhìn thấy: bao nhiêu việc đang chạy, đã xong, bị lỗi — và bấm vào xem chi tiết lỗi. |

> *"Tóm lại: toàn bộ chạy nội bộ, dữ liệu không ra ngoài, và mỗi thành phần có một nhiệm vụ rõ ràng — dễ bảo trì, dễ nâng cấp về sau."*

---

## 4. Demo trực tiếp (7 phút)

> *"Bây giờ xin mời anh/chị xem hệ thống chạy thật."*

### Bước 0 — Xác nhận hệ thống đang khoẻ

> *"Đầu tiên, chúng tôi hỏi hệ thống: 'Mọi thứ sẵn sàng chưa?'"*

```bash
curl http://localhost:8000/ready
```

> *"Trả về `ready` nghĩa là kho lưu trữ và máy AI đều đã sẵn sàng phục vụ."*

### Bước 1 — Nạp tài liệu (điểm nhấn: TRẢ LỜI TỨC THÌ)

> *"Trong thư mục này chúng tôi đã bỏ sẵn vài file mẫu: PDF, Word, ảnh scan. Giờ tôi ra lệnh nạp toàn bộ."*

```bash
curl -X POST http://localhost:8000/ingest/run
```

> *"Anh/chị để ý: hệ thống trả về ngay một mã công việc `job_id` và trạng thái `queued` — 'đã xếp hàng'. Chưa tới nửa giây. Người dùng được giải phóng ngay, không phải ngồi chờ."*

Kết quả mẫu:
```json
{ "job_id": "a1b2c3d4-...", "status": "queued" }
```

### Bước 2 — Theo dõi tiến độ (điểm nhấn: MINH BẠCH)

> *"Việc đang chạy nền. Bất cứ lúc nào tôi cũng có thể hỏi 'việc tới đâu rồi?' bằng mã công việc vừa nhận."*

```bash
curl http://localhost:8000/jobs/<job_id>
```

> *"Hệ thống trả về đầy đủ thông tin: đang chạy hay đã xong, xử lý được bao nhiêu file, bao nhiêu file **mới**, bao nhiêu file **trùng nên bỏ qua**, bao nhiêu file **được cập nhật lại**, mất bao nhiêu giây. Hoàn toàn minh bạch."*

Chỉ vào các con số khi đọc kết quả:
```json
{
  "status": "succeeded",
  "docs_processed": 3,   // file mới đã nạp
  "docs_skipped": 1,     // file trùng nội dung -> bỏ qua
  "docs_updated": 0,     // file sửa nội dung -> nạp lại
  "duration_seconds": 4.2
}
```

### Bước 3 — Tìm kiếm bằng câu hỏi tiếng Việt (điểm nhấn: GIÁ TRỊ CUỐI CÙNG)

> *"Và đây là thứ khách hàng thật sự cần: hỏi một câu, ra đúng thông tin."*

```bash
curl "http://localhost:8000/search?q=nội dung tôi cần tìm&top_k=5"
```

> *"Kết quả trả về các đoạn văn bản liên quan nhất, **sắp xếp theo độ khớp giảm dần**. Mỗi kết quả kèm: tên file gốc, điểm khớp, và một đoạn trích ngắn để xem trước. Nhân viên biết ngay thông tin nằm ở file nào."*

### Bước 4 — Bảng giám sát Flower (điểm nhấn: NHÌN THẤY MỌI THỨ)

> *"Cuối cùng, dành cho bộ phận vận hành — mở trình duyệt vào địa chỉ này."*

```
http://localhost:5555
```

> *"Đây là bảng điều khiển giám sát. Anh/chị thấy: có bao nhiêu công nhân đang hoạt động, hàng đợi còn bao nhiêu việc, lịch sử các việc đã xong / thất bại / thử lại. Nếu một việc lỗi, bấm vào là thấy nguyên nhân chi tiết. Không còn cảnh 'hệ thống chạy ngầm mà không ai biết nó làm gì'."*

---

## 5. Điểm nhấn "Tin cậy doanh nghiệp" (3 phút)

> *"Phần này giải thích vì sao hệ thống của chúng tôi khác một bản demo sinh viên — nó được thiết kế để chạy thật trong doanh nghiệp."*

**a) Không bao giờ nạp trùng, không bao giờ mất dữ liệu**
> *"Mỗi file được tính một 'dấu vân tay' theo nội dung. Ba trường hợp xử lý thông minh:"*
> - *File **mới** → nạp vào.*
> - *File **trùng y hệt** (dù đổi tên) → tự động bỏ qua, không tốn công.*
> - *File **cùng tên nhưng nội dung đã sửa** → tự xoá bản cũ, nạp bản mới. Không bao giờ để lẫn dữ liệu cũ và mới.*

**b) Chế độ "chạy thử" (dry-run) — xem trước không rủi ro**
> *"Trước khi nạp thật, anh/chị có thể bấm chạy thử để hệ thống báo: 'sẽ nạp X file mới, bỏ qua Y file trùng, tạo Z mẩu dữ liệu' — mà không hề động vào kho thật. Rất hữu ích khi xử lý khối lượng lớn."*
```bash
curl -X POST "http://localhost:8000/ingest/run?dry_run=true"
```

**c) Chống lỗi & phục hồi**
> *"Nếu một việc chẳng may thất bại, hệ thống lưu lại lý do và cho phép **thử lại** bằng một lệnh — mà vẫn giữ nguyên lịch sử cũ để truy vết. Một file lỗi cũng không làm sập cả lô: các file còn lại vẫn được xử lý bình thường."*

**d) Dữ liệu ở lại trong nhà**
> *"Xin nhấn mạnh lần nữa: AI chạy tại chỗ (Ollama), kho lưu trữ tại chỗ (Qdrant). Không một dòng tài liệu nào của quý công ty được gửi ra máy chủ bên ngoài."*

---

## 6. Chốt lại & Q&A (2 phút)

> *"Tóm tắt những gì anh/chị vừa thấy:"*
> 1. *Nạp mọi loại tài liệu — kể cả ảnh scan tiếng Việt — chỉ bằng một lệnh.*
> 2. *Hệ thống trả lời tức thì và xử lý nền, không bắt người dùng chờ.*
> 3. *Tìm kiếm theo ý nghĩa, ra đúng thông tin trong vài giây.*
> 4. *Minh bạch hoàn toàn: theo dõi được từng việc, giám sát được toàn hệ thống.*
> 5. *An toàn dữ liệu tuyệt đối: mọi thứ chạy nội bộ.*

> *"Đây mới là **nền móng**. Trên nền này, bước tiếp theo chúng ta có thể xây một trợ lý Hỏi–Đáp AI hoàn chỉnh cho toàn công ty. Xin mời anh/chị đặt câu hỏi."*

---

## 🔧 Phụ lục A — Sơ đồ kiến trúc chi tiết (deep-dive cho stakeholder kỹ thuật)

> **Khi nào dùng phần này:** Nếu trong buổi demo có anh/chị phụ trách IT / kỹ thuật muốn "nhìn vào bên trong", hãy mở sơ đồ dưới đây. Với khách thuần nghiệp vụ thì **bỏ qua** — sơ đồ "nhà máy" ở Phần 2 là đủ.
>
> *"Sơ đồ này cho thấy một yêu cầu đi xuyên qua hệ thống như thế nào, từ trái sang phải, qua từng tầng có trách nhiệm riêng biệt. Cách thiết kế phân tầng này giúp hệ thống dễ bảo trì và dễ mở rộng — sửa một tầng không làm hỏng tầng khác."*

```
 Entrypoint      API routes        Controllers        Async (Celery)      Services + Clients        External
 (cửa vào)       (tổng đài)        (điều phối)        (chạy nền)          (nghiệp vụ lõi)           (Docker)

 main.py    →    router  ┬→ jobs ───retry──────────▶ celery_app ─▶ tasks/ingest ─┬─▶ job_store ───────▶ Redis
   │              │      ├→ ingest ──enqueue────────▶     │                       ├─▶ ingest_pipeline
 middleware/      │      │      └─────────────────▶ ingest_controller ─(dry-run)──┘        │
 request_id       │      │                                                  ┌───────────────┤
                  │      ├→ search ───────────────▶ search_controller ──────┤               ├─▶ chunking_service
                  │      └→ health ──────────────▶ health_controller        ├─▶ reader_service ─▶ parser_service ─▶ ocr_service
                  │                                                         ├─▶ identity_service
                  │                                                         ├─▶ embedding_service ──────────────────▶ Ollama
                  │                                                         └─▶ qdrant_client ──────────────────────▶ Qdrant
                  │
  Cross-cutting:  config (Settings)  +  schemas/   ── dùng xuyên suốt mọi tầng
```

**Lời thoại theo từng tầng (đọc từ trái sang phải):**

1. **Cửa vào — `main.py` + `middleware/request_id`:**
   > *"Mọi yêu cầu đi vào đều được gắn một 'mã định danh' riêng. Nhờ đó khi cần truy vết, chúng tôi biết chính xác một yêu cầu đã đi qua những đâu — rất quan trọng khi vận hành thật."*

2. **Tổng đài — `api/routes` (router):**
   > *"Tầng này chỉ làm một việc: nhận yêu cầu và phân về đúng luồng — nạp tài liệu, tìm kiếm, tra cứu công việc, hay kiểm tra sức khoẻ. Nó không tự xử lý gì cả, giống một tổng đài chuyển cuộc gọi."*

3. **Điều phối — `controllers/`:**
   > *"Đây là nơi chứa logic nghiệp vụ. Chúng tôi cố tình tách nó khỏi tầng tiếp nhận HTTP, để sau này nếu đổi giao diện — ví dụ thêm ứng dụng di động — thì phần lõi vẫn giữ nguyên, không phải viết lại."*

4. **Chạy nền — `Async (Celery)`:**
   > *"Với việc nặng như nạp hàng trăm file, yêu cầu được 'đẩy' sang đây để công nhân xử lý nền. Người dùng nhận phản hồi ngay, còn công việc thật chạy độc lập. Endpoint `retry` và `enqueue` chính là hai cửa đẩy việc vào tầng này."*

5. **Nghiệp vụ lõi — `services/` + `clients/`:**
   > *"Đây là 'dây chuyền sản xuất': `reader` đọc file → `parser` bóc chữ (gọi `ocr` khi gặp ảnh scan) → `identity` tính vân tay chống trùng → `chunking` cắt nhỏ → `embedding` biến chữ thành vector → `qdrant_client` lưu vào kho. `ingest_pipeline` đóng vai nhạc trưởng nối các bước này lại; `job_store` ghi nhớ tiến độ."*

6. **Bên ngoài — `External (Docker)`:**
   > *"Ba dịch vụ nền tảng chạy trong Docker: **Redis** giữ hàng đợi và trạng thái, **Ollama** làm AI, **Qdrant** làm kho vector. Tất cả nằm trong mạng nội bộ, cô lập khỏi Internet."*

7. **Xuyên suốt — `config` + `schemas`:**
   > *"Một điểm cấu hình tập trung (`config`) và các khuôn dữ liệu chuẩn (`schemas`) được dùng ở mọi tầng — đảm bảo toàn hệ thống nói cùng một 'ngôn ngữ', giảm lỗi khi mở rộng."*

> **Câu chốt cho phần kỹ thuật:**
> *"Điểm mấu chốt của thiết kế này là **tách bạch trách nhiệm** (separation of concerns): tầng tiếp nhận, tầng nghiệp vụ, tầng chạy nền và hạ tầng bên ngoài đều độc lập. Đó là lý do hệ thống có thể mở rộng — thêm công nhân để chạy nhanh hơn, đổi kho vector, hay nâng cấp model AI — mà không phải đập đi xây lại."*

---

## 📌 Phụ lục B — Câu hỏi khách hay hỏi & cách trả lời

| Khách hỏi | Trả lời gợi ý |
|-----------|---------------|
| *"Dữ liệu của tôi có bị gửi lên mạng không?"* | Không. Toàn bộ AI và kho lưu trữ chạy trên máy chủ của quý công ty. Không cần Internet để tìm kiếm. |
| *"Nạp được bao nhiêu file cùng lúc?"* | Không giới hạn cứng. Nhờ xử lý song song, càng thêm công nhân (worker) thì càng nhanh — mở rộng dễ dàng. |
| *"File Excel / ảnh chụp có đọc được không?"* | Được. Hỗ trợ PDF, Word, CSV, và ảnh scan qua công nghệ nhận diện chữ (OCR) hai ngôn ngữ Việt–Anh. |
| *"Lỡ một file bị lỗi thì sao?"* | Hệ thống ghi lại lý do, bỏ qua file đó và tiếp tục phần còn lại. Sau đó có thể thử lại riêng file lỗi. |
| *"Chi phí vận hành thế nào?"* | Toàn bộ là phần mềm mã nguồn mở, miễn phí bản quyền. Chỉ cần một máy chủ (có GPU thì nhanh hơn). |
| *"Bao lâu triển khai được?"* | Bản chạy được cài trong vài phút bằng một lệnh Docker. Việc tuỳ biến theo nghiệp vụ mới cần thời gian. |

---

### ✅ Checklist trước giờ demo
- [ ] `docker compose up --build -d` đã chạy, chờ 1–2 phút cho "healthy".
- [ ] `curl http://localhost:8000/ready` trả về sẵn sàng.
- [ ] Đã bỏ vài file mẫu (PDF/Word/ảnh) vào thư mục `data/inbox`.
- [ ] Mở sẵn tab trình duyệt `http://localhost:5555` (Flower).
- [ ] Chuẩn bị sẵn 1 câu truy vấn tiếng Việt khớp với nội dung file mẫu.
- [ ] (Tuỳ chọn) Chạy trước `bash scripts/test_ingest.sh` để chắc chắn luồng thông suốt.

---

## 🧩 Phụ lục C — Những chi tiết làm nên chất lượng (điểm nhấn kỹ thuật)

> **Khi nào dùng:** Khi muốn chứng minh hệ thống không chỉ "chạy được" mà còn **chính xác, an toàn, và có kiểm chứng**. Có thể lồng vào Phần 5 hoặc trả lời khi khách hỏi sâu.
>
> *"Sau đây là vài chi tiết 'ẩn dưới nắp ca-pô' — thứ khách hàng không nhìn thấy nhưng lại quyết định hệ thống có đáng tin để dùng thật hay không."*

### 1. "Dấu vân tay" cho mỗi tài liệu — chống trùng, chống sót

> *"Mỗi file được tính một mã đặc trưng duy nhất dựa trên **nội dung** (kỹ thuật gọi là SHA-256). Hai file đặt tên khác nhau nhưng nội dung y hệt sẽ ra cùng một mã — nên hệ thống biết ngay là trùng và không nạp lại. Ngược lại, chỉ cần sửa một chữ trong file, mã sẽ đổi hoàn toàn — hệ thống hiểu đây là bản mới và cập nhật lại."*

> *"Điểm tinh tế cho vận hành: chúng tôi đọc file theo từng phần nhỏ 8KB thay vì nạp cả file vào bộ nhớ. Nhờ vậy dù file nặng hàng trăm MB, hệ thống cũng không bị tràn bộ nhớ."*

**Nói khi khách hoài nghi:** *"Đây không phải lời hứa suông — chúng tôi có bài kiểm thử tự động chứng minh: hai file khác tên cùng nội dung ra cùng mã, và file sửa nội dung ra mã khác."* *(tham chiếu: `tests/test_identity_service.py`)*

### 2. Mỗi mẩu dữ liệu đều "có lý lịch" trong kho

> *"Khi lưu vào kho vector, chúng tôi không chỉ lưu ý nghĩa của đoạn văn, mà đính kèm cả lý lịch: thuộc file nào, mã nội dung, kích thước, thời điểm nạp, phiên bản thứ mấy. Nhờ vậy về sau luôn truy được nguồn gốc từng thông tin — rất quan trọng cho kiểm toán và độ tin cậy."*

### 3. Chế độ "xem trước" (dry-run) — quyết định trước khi hành động

> *"Trước khi nạp thật, anh/chị bấm chế độ xem trước. Hệ thống chạy đầy đủ mọi bước tính toán nhưng **không ghi gì vào kho**, rồi trả về bản ước tính rõ ràng."*

```bash
curl -X POST "http://localhost:8000/ingest/run?dry_run=true"
```

Chỉ vào từng con số khi đọc kết quả:
| Trường trả về | Ý nghĩa cho khách |
|---------------|-------------------|
| `files_new` | Số file mới sẽ được nạp |
| `files_skipped_duplicate` | Số file trùng sẽ được bỏ qua (tiết kiệm công) |
| `files_to_update` | Số file đã sửa, sẽ được cập nhật lại |
| `estimated_chunks` | Số mẩu văn bản dự kiến tạo ra |
| `vectors_to_create` | Số điểm dữ liệu mới thêm vào kho |
| `vectors_to_delete` | Số điểm dữ liệu cũ sẽ bị xoá (khi cập nhật) |
| `dry_run: true` | Xác nhận đây chỉ là ước tính, chưa động vào kho |

> *"Cực kỳ hữu ích khi xử lý khối lượng lớn: anh/chị nhìn trước hậu quả rồi mới quyết định, không có rủi ro bất ngờ."*

### 4. Kết quả tìm kiếm rõ ràng, sắp xếp theo độ khớp

> *"Mỗi kết quả tìm kiếm trả về theo một khuôn chuẩn, sắp xếp từ khớp nhất xuống, gồm 6 thông tin để người dùng tin và kiểm chứng được:"*

- **`source_file`** — thông tin nằm ở file nào.
- **`score`** — mức độ khớp (càng cao càng liên quan).
- **`excerpt`** — đoạn trích ngắn (tối đa 200 ký tự) để xem trước ngay, **lấy nguyên văn** từ tài liệu chứ không do AI bịa ra.
- **`chunk_id` / `doc_id`** — mã định vị chính xác đoạn và tài liệu gốc.
- **`metadata`** — lý lịch kèm theo (phiên bản, ngày nạp...).

> *"Điểm quan trọng: đoạn trích là **văn bản thật trong tài liệu**, không phải câu do AI sinh ra — nên không có chuyện 'bịa thông tin'. Người dùng luôn kiểm chứng được."*

### 5. Có bài kiểm thử end-to-end tự động

> *"Toàn bộ luồng — nạp tài liệu, chờ xử lý xong, rồi tìm kiếm và kiểm tra có kết quả — đều được đóng gói thành một kịch bản kiểm thử tự động chạy bằng một lệnh. Mỗi lần nâng cấp, chúng tôi chạy lại để chắc chắn không có gì bị hỏng."*

```bash
bash scripts/test_ingest.sh
```

> *"Nó tự động: gọi nạp → liên tục hỏi 'xong chưa?' đến khi thành công → tìm kiếm thử → khẳng định có kết quả trả về. Xanh là đạt, đỏ là có vấn đề — minh bạch và lặp lại được."*

> **Câu chốt cho phụ lục này:**
> *"Những chi tiết này cho thấy sự khác biệt giữa một bản demo và một sản phẩm dùng được thật: chống trùng lặp, truy được nguồn gốc, xem trước an toàn, kết quả không bịa, và có kiểm thử tự động bảo chứng."*


# --- Source: OPENWEBUI_AND_RAG_MONITORING_GUIDE.md ---

# HƯỚNG DẪN KIẾN TRÚC RAG HYBRID, MONITORING & TÍCH HỢP OPENWEBUI
**Dự án:** Hội Bàn Tròn — Document Ingestion Pipeline with Monitoring
**Phiên bản:** Sprint 3 Update

---

## 1. Tổng quan Kiến trúc "Giao diện Kép" (Dual-UI Architecture)

Hệ thống được thiết kế phân tách vai trò rõ ràng giữa **Quản trị / Kỹ sư dữ liệu** và **Người dùng cuối (End-User)**:

```
[ NẠP TRI THỨC - ENTERPRISE INGESTION ]         [ HỎI ĐÁP - END-USER CHAT ]
(Admin / Kỹ sư dữ liệu)                         (Nhân viên / Khách hàng)
       |                                                |
       v                                                v
 Thả file vào data/inbox (hoặc POST /upload)   Chat trên OpenWebUI (:3000)
       |                                                |
       v                                                v
 [ Kafka -> Celery Worker :8000 ]                [ Model: hoibantron-rag-hybrid ]
       |                                                |
       +----- Băm BM25 Sparse + Dense                   |
       |      (GPU Ollama nomic-embed-text)             |
       v                                                |
 [ Vector DB Qdrant (Kho tri thức chuẩn) ] <--(RAG Fusion)--+
```

1. **Giao diện Dashboard Quản trị (`http://localhost:8000/`):**
   - Đặt tiêu đề web: **`HoiBanTron AI — Ingestion Dashboard`**.
   - Chuyên theo dõi thời gian thực tiến trình nạp tài liệu (`25% -> 50% -> 100%`) qua giao thức **WebSocket** + **Redis Pub/Sub**.
   - Giám sát tự động chất lượng AI với bộ chấm điểm **RAG Triad (LLM-as-a-Judge)** chạy ngầm bằng Celery Beat.
2. **Giao diện Người dùng cuối - OpenWebUI (`http://localhost:3000/`):**
   - Kết nối trực tiếp với Backend Hội Bàn Tròn thông qua giao thức chuẩn **OpenAI API Compatible (`/v1/chat/completions`)**.
   - Cung cấp trải nghiệm Chat hỏi đáp mượt mà, hỗ trợ Server-Sent Events (SSE) Streaming.

---

## 2. Các điểm sáng Kỹ thuật (Technical Highlights)

### 2.1. RAG Fusion (Multi-Query Expansion)
- Khi câu hỏi của người dùng có độ dài từ 5 từ trở lên (`WORD_THRESHOLD = 5`), hệ thống kích hoạt LLM `llama3.2` để tự động bẻ nhỏ câu hỏi phức tạp thành **3 câu hỏi con (`sub_queries`)**.
- **Sub-query Quality Filter:** Bộ lọc Regex & Token gạt bỏ các câu hỏi rác hoặc lời giải thích dư thừa, tự động fallback về câu hỏi gốc nếu cần thiết.

### 2.2. Hybrid Retrieval (BM25 + Dense RRF Fusion)
- Tìm kiếm song song trên 2 nhánh:
  - **Sparse Branch:** Băm từ khóa bằng thuật toán BM25 (BLAKE2b).
  - **Dense Branch:** Embed ngữ nghĩa AI bằng mô hình `nomic-embed-text` trên GPU NVIDIA RTX 5060 (CUDA).
- Hội tụ điểm số bằng thuật toán **Reciprocal Rank Fusion (RRF)** giúp loại bỏ hoàn toàn sai lệch khi tìm kiếm từ viết tắt hoặc mã số tài liệu.

### 2.3. Lá chắn Chống Ảo giác (Hallucination Guardrail)
- Nếu điểm độ tương đồng lớn nhất trong các chunk tìm thấy (`top_score`) **dưới ngưỡng 0.65 (`RAG_MIN_SCORE = 0.65`)**, hệ thống tự động từ chối trả lời:
  > *"Không tìm thấy thông tin đủ tin cậy trong tài liệu để trả lời câu hỏi của bạn."*

---

## 3. Hướng dẫn Tích hợp OpenWebUI (Cổng 3000)

### 3.1. Kết nối Model AI vào OpenWebUI — Alex Dang Pro / Alex Dang Flash
Backend `fpt-api:8000` cung cấp 2 endpoints tương thích 100% với chuẩn OpenAI API:
- `GET /v1/models`: Trả về danh sách model.
- `POST /v1/chat/completions`: Xử lý hỏi đáp RAG Hybrid (Hỗ trợ Stream SSE).

`/v1/models` trả về **2 model**, cùng pipeline RAG Hybrid nhưng khác nhau ở 3 điểm
(xem `PRO_TEMPERATURE`/`PRO_TOP_K`/`FLASH_TOP_K` trong `openai_compat.py`):
- **Alex Dang Pro** (`alex-dang-pro`) — bật RAG Fusion (multi-query expansion —
  khi câu hỏi ≥ `MULTI_QUERY_WORD_THRESHOLD` từ, gọi thêm 1 lượt Ollama sinh
  sub-query rồi retrieve song song); `temperature=0.3` (bám tài liệu chặt hơn,
  giảm ảo giác/suy diễn ngoài ngữ cảnh); `top_k` cao hơn (= `settings.top_k`,
  retrieve nhiều chunk hơn, giảm bỏ sót thông tin liên quan).
- **Alex Dang Flash** (`alex-dang-flash`) — tắt hẳn RAG Fusion, luôn retrieve
  đúng 1 lượt bằng câu hỏi gốc; `temperature` mặc định Ollama (không truyền);
  `top_k` thấp hơn (tối đa 5).

Sau khi GPU chạy 100% (xem §2.3 / fix `OLLAMA_NUM_PARALLEL`), cả 2 model đều
nhanh (đo thực tế ~5-10s/câu trên máy hiện tại) — khác biệt tốc độ Pro/Flash
không còn lớn như trước; Pro giờ "VIP hơn" chủ yếu ở độ chính xác/độ sâu ngữ
cảnh, không phải vì đánh đổi tốc độ.

Chọn model bằng cách truyền `"model": "alex-dang-pro"` hoặc `"alex-dang-flash"`
trong request `/v1/chat/completions` (Pipe ở dưới tự forward đúng giá trị này).

**Quan trọng:** OpenWebUI **không đọc được** field `sources`/`citations` tùy chỉnh khi
kết nối kiểu "Direct Connection" (Admin > Connections > OpenAI API) — citation hiện ra
chỉ là do LLM tự viết `[Nguồn: ...]` trong text, không phải badge bấm-xem-được, và
không đảm bảo đúng top-5 theo điểm. Để có citation badge THẬT, dùng **Pipe function**
(xem §3.3) thay vì Direct Connection.

#### Cài Pipe function (khuyến nghị — có citation badge thật):
1. Chạy `python scripts/setup_openwebui_pipe.py`, copy phần code in ra (`PIPE_CODE`).
2. Mở **`http://localhost:3000`** (đăng nhập quyền Admin).
3. **Admin Settings -> Functions -> `+` (Create Function)**, paste code vào, Save.
4. Bấm icon **Valves** (bánh răng) của function vừa tạo, điền `RAG_API_KEY` = giá trị
   `OPENAI_COMPAT_API_KEY` trong `.env`. `RAG_API_BASE_URL` để mặc định nếu chạy cùng
   máy Docker Desktop.
5. Bật (enable) function. Tại màn hình Chat, chọn **"Alex Dang Pro"** hoặc
   **"Alex Dang Flash"** trong dropdown model (Pipe này là 1 "manifold" — 1
   function, 2 model chọn được, xem §3.3).
6. Nếu trước đó đã tạo Direct Connection (mục cũ bên dưới), nên xoá/tắt nó trong
   Admin > Connections để tránh model trùng tên trong dropdown.

#### Cách cũ — Direct Connection (KHÔNG có citation badge thật, chỉ dùng nếu không cần citation):
1. **Settings (Cài đặt)** ở góc dưới bên trái -> **Admin Settings** -> **Connections**.
2. Tại phần **OpenAI API**, nhấp nút **`+` (Add Connection)**:
   - **API Base URL:** `http://fpt-api:8000/v1` (hoặc `http://host.docker.internal:8000/v1` / IP LAN).
   - **API Key:** giá trị `OPENAI_COMPAT_API_KEY` trong `.env`.
3. Bấm nút **Verify Connection** (tải lại model) -> Báo màu xanh lá cây thành công.

---

### 3.2. Upload tài liệu từ OpenWebUI vào `data/inbox` (tự động, không cần thao tác)

OpenWebUI **không** gọi endpoint `/v1/files` của ta khi user kéo-thả file vào khung
chat — nó ghi file vào thư mục uploads của chính nó rồi tự ingest vào RAG nội bộ.
Vì vậy cầu nối được làm ở tầng volume: `docker-compose.yml` bind thư mục uploads đó
vào **trong** `data/inbox`.

```yaml
  open-webui:
    volumes:
      - open_webui_data:/app/backend/data
      - ./data/inbox/openwebui:/app/backend/data/uploads   # ← cầu nối
```

Luồng chạy hoàn toàn tự động:

```
User kéo file vào khung chat OpenWebUI
  → /app/backend/data/uploads/<uuid>_baocao.pdf
  → host: data/inbox/openwebui/<uuid>_baocao.pdf
  → file-watcher (inotify, đệ quy trên data/inbox) → Kafka document-file-events
  → ingest-worker → parse → chunk → embed → Qdrant
  → Dashboard Tab 1, hàng "inbox" sáng lên
```

Ghi chú:
- File **không bị xóa** sau khi nạp, nên OpenWebUI vẫn dùng được bản của nó.
- User xóa file trong OpenWebUI → watcher phát event `REMOVED` → vector tự bị gỡ
  khỏi Qdrant. Hai bên luôn đồng bộ.
- Tên file có tiền tố uuid của OpenWebUI được cắt bỏ khi **hiển thị** citation
  (`rag_service.display_name`); `source_file` trong Qdrant vẫn giữ nguyên.
- Thư mục `data/inbox/openwebui/` phải tồn tại trước khi `docker compose up`, nếu
  không Docker tạo nó với quyền root (đã có sẵn `.gitkeep` trong repo).
- Có độ trễ vài giây tới vài phút giữa lúc upload và lúc hỏi được qua RAG của ta.
  Trong lượt chat đầu tiên, ngữ cảnh vẫn do RAG nội bộ OpenWebUI cung cấp.

Đường **tuỳ chọn** (gọi API thủ công, dùng cho script/tự động hoá): xem
`scripts/setup_openwebui_tool.py` — Tool gọi `POST /ingest/upload` bằng multipart
field `files`.

---

### 3.3. Citation theo chunk trong câu trả lời

`POST /v1/chat/completions` (backend, không đổi gì) trả sẵn trường `sources` +
`citations` — mỗi entry là **một chunk**, kèm `source`/`document`/`metadata`
(`chunk_id`, `doc_id`, `score`), sắp xếp giảm dần theo điểm. Khi stream, trường này
nằm trong 1 SSE chunk riêng (`"choices": []`) gửi TRƯỚC nội dung câu trả lời.

**OpenWebUI không tự đọc field này** nếu dùng Direct Connection — đây là dữ liệu
dành cho **Pipe function** (`scripts/setup_openwebui_pipe.py`, xem §3.1) tiêu thụ:
Pipe gọi `/v1/chat/completions`, đọc từng chunk, và với mỗi phần tử trong `sources`
gọi `await __event_emitter__({"type": "source", "data": src})` — đây mới là cơ chế
OpenWebUI thật sự hiểu để render badge nguồn bấm-xem-được (xem
[docs.openwebui.com — Events](https://docs.openwebui.com/features/extensibility/plugin/development/events/)).

Pipe là 1 **manifold** (`self.type = "manifold"`, có `async def pipes()`) — 1
function trả về 2 model (`alex-dang-pro`/`alex-dang-flash`, xem §3.1). OpenWebUI
gắn thêm prefix trước dấu `.` vào `body["model"]` khi gọi `pipe()`
(vd `alex-dang-rag.alex-dang-flash`); Pipe chỉ so khớp chuỗi con
(`"alex-dang-flash" in raw_model`) thay vì parse cứng vị trí dấu chấm, để không
phụ thuộc định dạng prefix chính xác của từng phiên bản OpenWebUI.

`RagService._append_citations_footer` (chèn khối `📌 Trích dẫn` vào cuối `answer`)
là đường dự phòng cho các endpoint KHÔNG tự dựng citation riêng (vd `/rag/stream`
thô). `/rag/chat` và `/v1/chat/completions` gọi `RagService.ask(..., include_footer=False)`
vì cả hai đã trả `sources` có cấu trúc riêng — bật `include_footer=True` sẽ hiện
trùng thông tin citation 2 lần trong cùng câu trả lời.

Kiểm tra nhanh citation thô (không qua Pipe):
```bash
curl -s localhost:8000/v1/chat/completions -H 'Content-Type: application/json' \
  -H 'Authorization: Bearer <OPENAI_COMPAT_API_KEY>' \
  -d '{"messages":[{"role":"user","content":"<câu hỏi>"}]}' \
  | jq '.sources[] | {name: .source.name, chunk: .metadata[0].chunk_id, score: .metadata[0].score}'
```

---

## 4. API Endpoints mới

| Endpoint | Method | Mô tả |
| :--- | :--- | :--- |
| **`/ingest/upload`** | `POST` | Upload tài liệu vào `data/inbox/manual`. **multipart**, field `files` (nhận nhiều file), query `auto_run` / `dry_run`. |
| **`/v1/files`** | `POST` | Upload chuẩn OpenAI (field `file`). Dành cho client gọi API thủ công — OpenWebUI không tự gọi endpoint này. |
| **`/v1/models`** | `GET` | Danh sách model tương thích chuẩn OpenAI (`id: hoibantron-rag-hybrid`). |
| **`/v1/chat/completions`** | `POST` | Nhận tin nhắn chuẩn OpenAI, chạy qua luồng RAG Hybrid & RAG Fusion, trả kèm `sources`/`citations`. |

---

## 5. Test S3 ingestion bằng LocalStack (không cần tài khoản AWS)

Cơ chế: S3 Event Notification → SQS → `scheduler` long-poll → Kafka → `ingest-worker`
tải file bằng boto3 → chunk/embed → Qdrant. Không có polling định kỳ.

```bash
# 1. Bật connector trong .env
S3_ENABLED=true

# 2. Bật LocalStack + rebuild scheduler/ingest-worker
make s3-up

# 3. Chờ init script tạo bucket + queue + notification
docker compose logs --tail=30 localstack | grep localstack-init

# 4. Xác nhận hạ tầng đã sẵn sàng
docker exec fpt-localstack awslocal s3 ls
docker exec fpt-localstack awslocal sqs list-queues
docker exec fpt-localstack awslocal s3api get-bucket-notification-configuration --bucket documents

# 5. Xác nhận scheduler đang long-poll SQS
docker compose logs --tail=50 scheduler | grep -i s3

# 6. Nạp 1 file test vào bucket
make s3-seed FILE=data/inbox/<file-có-sẵn>.pdf

# 7. Theo dõi luồng chạy
make logs-s3
#   scheduler    : "S3Watch phát created s3/documents/<file>"
#   ingest-worker: "Nạp 's3/documents/<file>' xong [action=created, chunks=N]"

# 8. Dashboard Tab 1 → hàng "s3" sáng lên kèm log
# 9. Xác nhận đã vào Qdrant
curl -s 'http://localhost:8000/search?q=<từ khóa>&top_k=3' | jq '.[].source_file'
#   → "s3/documents/<file>.pdf"

# 10. Bản archive trên host
ls -la data/s3/

# 11. Test xóa (ObjectRemoved → gỡ vector khỏi Qdrant)
docker exec fpt-localstack awslocal s3 rm s3://documents/<file>.pdf
```

**Nếu không chạy, kiểm tra theo thứ tự:**

| Triệu chứng | Kiểm tra |
| :--- | :--- |
| Scheduler không log gì về S3 | `docker exec fpt-scheduler env \| grep S3_ENABLED` — phải là `true`; nếu vừa sửa `.env` thì cần restart container |
| Có file trong bucket nhưng queue rỗng | `awslocal s3api get-bucket-notification-configuration --bucket documents` — phải có `QueueConfigurations` |
| Queue có message nhưng worker im | Xem log `ingest-worker`; kiểm tra network — `scheduler`/`ingest-worker`/`localstack` đều phải ở `ragnet` |
| File vào bucket nhưng bị bỏ qua âm thầm | Đuôi file phải nằm trong `SUPPORTED_EXTENSIONS` (`s3_watch_service.py` lọc trước khi phát event) |


# --- Source: test_scenario_pipeline.md ---

# Kịch Bản Test Chi Tiết — Luồng Data Pipeline 5 Nguồn Nạp (UAT Checklist Cùng Khách Hàng)

Tài liệu này là **kịch bản test thực thi từng bước** (không phải tài liệu kiến trúc — xem [`ingestion_pipeline.md`](./ingestion_pipeline.md) để hiểu thiết kế tổng thể) dùng để chạy trực tiếp cùng khách hàng, kiểm tra luồng nạp tài liệu qua **5 nguồn**: **Inbox** (upload thủ công), **Google Drive**, **Email**, **AWS S3 / LocalStack**, **Telegram Bot**.

Trọng tâm: với mỗi nguồn, người test biết **chính xác dòng log nào sẽ nhảy trên terminal**, ở **container nào**, theo **thứ tự nào** — từ lúc file được phát hiện cho đến lúc vector của nó nằm trong Qdrant và tìm kiếm được. Mọi log trích dẫn trong tài liệu này đều lấy **nguyên văn từ source code** (kèm `file:line`), không diễn giải hay suy đoán.

---

## 0. Quy Ước Đọc Tài Liệu

- Mỗi bước hành động đánh số `1.`, `2.`... — có thể copy-paste chạy trực tiếp.
- Log mong đợi được đặt trong khối code, **giữ nguyên định dạng thật** sẽ thấy trên terminal (kể cả khi không có timestamp — xem mục 2.4 vì sao).
- Cuối mỗi Test Case (TC) có ô kết quả dạng checkbox để tick khi chạy cùng khách hàng:
  ```
  - [ ] Pass — log/kết quả khớp đúng như mô tả
  - [ ] Fail — ghi log thực tế nhận được vào ô Ghi chú
  ```
- File mẫu dùng xuyên suốt: tạo **1 file** (PDF/DOCX/TXT ngắn) chứa 1 cụm từ **duy nhất, không trùng dữ liệu thật đã có trong hệ thống**, ví dụ chèn dòng `MA_TEST_INGESTION_20260805` vào nội dung. Cụm từ này dùng làm truy vấn xác nhận cuối (mục "Xác nhận cuối" của mỗi TC) — tránh việc tìm thấy kết quả trùng do dữ liệu cũ đã có sẵn trong Qdrant.

---

## 1. Chuẩn Bị Môi Trường (Pre-flight Checklist — làm 1 lần trước khi test)

### 1.1 Cấu hình `.env`

- [ ] `cp .env.example .env` (nếu chưa có `.env`).
- [ ] **Lưu ý quan trọng**: `.env.example` đã **bật sẵn** `GDRIVE_ENABLED=true`, `GDRIVE_STREAM_MODE=true`, `GDRIVE_WEBHOOK_ENABLED=true`, `S3_ENABLED=true`, `EMAIL_ENABLED=true`, `TELEGRAM_WEBHOOK_ENABLED=true` — chỉ còn thiếu **credential thật** theo bảng dưới.

| Nguồn | Biến bắt buộc điền tay | Ghi chú |
|---|---|---|
| Google Drive | `GDRIVE_FOLDER_ID`, file JSON Service Account đặt đúng đường dẫn `GDRIVE_CREDENTIALS_PATH` (mặc định `capable-pixel-...json`, mount qua `docker-compose.yml`) | File JSON nằm trong `.gitignore`, không commit vào repo — khách hàng tự cấp. |
| Email | `EMAIL_IMAP_USERNAME`, `EMAIL_IMAP_APP_PASSWORD` (App Password 16 ký tự, không phải mật khẩu đăng nhập thường) | `.env.example` đặt sẵn `EMAIL_IMAP_HOST=imap.gmail.com`. |
| Telegram | `TELEGRAM_BOT_TOKEN` | Lấy từ BotFather. `TELEGRAM_WEBHOOK_SECRET` để trống sẽ tự sinh. |
| S3 | *(không cần)* | Dùng LocalStack giả lập — `.env.example` đã đặt `S3_ACCESS_KEY_ID=test`/`S3_SECRET_ACCESS_KEY=test`, không cần tài khoản AWS thật. |
| Inbox | *(không cần)* | Chạy được ngay, không phụ thuộc credential ngoài. |

### 1.2 Dựng stack

- [ ] `make up` — dựng **toàn bộ** stack, đã tự động gồm `--profile webhook --profile s3` (khai báo tại `Makefile:16`, biến `COMPOSE`) nên không cần nhớ thêm cờ `--profile`. **Không** dùng `docker compose up -d` trơn tay — sẽ thiếu 4 container `webhook-receiver`/`cloudflared`/`tunnel-registrar`/`localstack`, khiến GDrive-webhook/Telegram/S3 không hoạt động (xem Phụ lục A).
- [ ] `make ps` — đối chiếu đủ container sau đều `Up`/`healthy`:

| Container | Vai trò trong test |
|---|---|
| `fpt-api` | Endpoint upload/search/dashboard |
| `fpt-qdrant`, `fpt-ollama`, `fpt-redis`, `fpt-kafka` | Hạ tầng lõi |
| `fpt-ingest-worker` | Nơi in log kết quả cuối cùng của MỌI nguồn |
| `fpt-file-watcher` | Log phát hiện — nguồn Inbox |
| `fpt-scheduler` | Log phát hiện (poll) — GDrive fallback, log detection — Email, S3, log vòng lặp đăng ký webhook GDrive/Telegram |
| `fpt-webhook-receiver` | Log xử lý webhook thật — GDrive push, Telegram |
| `fpt-cloudflared`, `fpt-tunnel-registrar` | Hạ tầng public tunnel cho 2 webhook trên |
| `fpt-localstack` | Giả lập S3 + SQS |

### 1.3 Đối chiếu Dashboard

- [ ] Mở frontend, vào **Tab 4 "System Health & Monitoring"** → mục "🔌 Sức Khỏe Nguồn Nạp" — cả 5 dòng (Inbox/GDrive/S3/Email/Telegram) chuyển từ "đã tắt"/"lỗi" sang **"kết nối"** (chấm xanh). Nguồn nào chưa xanh → dừng lại xử lý theo Phụ lục A trước khi test nguồn đó.

### 1.4 Bố trí terminal

Khuyến nghị mở song song các pane sau (dùng lệnh `make` có sẵn, không cần nhớ tên container):

```
make logs-watcher          # Inbox
make logs-ingest-worker    # DÙNG CHUNG cho cả 5 nguồn — log kết quả cuối luôn ở đây
make logs-scheduler        # GDrive poll, Email, S3, đăng ký webhook
make logs-tunnel           # GDrive webhook + Telegram webhook (webhook-receiver + cloudflared + tunnel-registrar)
make logs-s3               # LocalStack + scheduler + ingest-worker gộp sẵn cho test S3
```

---

## 2. Cách Quan Sát Toàn Bộ Luồng End-to-End

### 2.1 Sơ đồ đường đi

```
Nguồn → Watcher/Detector (phát hiện) → Kafka "document-file-events" → IngestWorker (chunk/embed/upsert) → Qdrant
```

### 2.2 ⚠️ Điều quan trọng nhất cần biết trước khi test

**Terminal log KHÔNG BAO GIỜ hiện trạng thái "đang xử lý/processing".** Trạng thái này chỉ tồn tại dưới dạng Redis Pub/Sub (kênh `pipeline_updates`), được `app/main.py` relay qua WebSocket (`/ws/pipeline-status`) ra **Dashboard Tab 1 "Data Ingestion Pipeline"** — đây là nơi DUY NHẤT thấy các bước `queued → read_and_parse → chunking → embedding → indexing → completed` theo thời gian thực. Nếu khách hàng hỏi "sao im lặng giữa chừng, có bị treo không?" — đây là hành vi bình thường của terminal, hãy trỏ họ sang dashboard.

| Bước pipeline | Có log terminal? | Có trên Dashboard (Tab 1)? |
|---|:---:|:---:|
| Phát hiện file (watcher/detector) | ✅ Có (riêng theo từng nguồn — xem mục 3) | ❌ |
| Publish vào Kafka | ✅ Có (dùng chung mọi nguồn, mục 2.5) | ❌ |
| Queued (chờ tới lượt Semaphore) | ❌ **Không có dòng log nào** | ✅ Realtime |
| Parse | ✅ Có (đã bổ sung — mục 2.5) | ✅ Realtime |
| Chunk | ✅ Có (đã bổ sung — mục 2.5) | ✅ Realtime |
| Embed | ✅ Có — nhịp `httpx` (mục 2.5), không phải log nghiệp vụ | ✅ Realtime |
| Ghi vào Qdrant + kết quả cuối | ✅ Có (mục 2.5 — dòng quan trọng nhất) | ✅ |

> **Lưu ý**: 2 dòng "Parse"/"Chunk" ở trên **không có sẵn** trong bản gốc — đã bổ sung thêm `logger.info()` tại đúng các điểm hiện có (`_step()` trong `ingest_pipeline.py`, vốn chỉ gửi Redis cho Dashboard) để lấp khoảng trống quan sát trên terminal. Nếu môi trường khách hàng chưa deploy bản có thay đổi này, 2 bước đó vẫn im lặng — xem mục 2.5 để biết chính xác log mong đợi.

### 2.3 Cách trace 1 file xuyên suốt log

Dùng **`source_path`** (chuỗi, vd `manual/bao_cao.pdf`, `gdrive/hop_dong/a.pdf`) để `grep` — **không dùng `doc_id`** (UUID5 tính từ source, gần như không bao giờ được in ra bất kỳ dòng log nào, chỉ dùng làm Kafka message key và Qdrant `doc_id` nội bộ).

```bash
docker compose logs -f ingest-worker | grep --line-buffered "bao_cao.pdf"
```

### 2.4 3 định dạng log khác nhau theo container (đừng nhầm là lỗi)

| Container | Cấu hình logging | Định dạng thấy trên terminal |
|---|---|---|
| `api` | `setup_logging()` (`main.py:19`) | JSON 1 dòng/record: `{"timestamp":..., "level":..., "logger":..., "message":...}` |
| `ingest-worker`, `file-watcher`, `scheduler` | `logging.basicConfig(level=INFO)` không set `format` | Plain text, **không có timestamp**: `INFO:<logger>:<message>` |
| `webhook-receiver` | `logging.basicConfig(level=INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")` (`webhook_receiver.py:28-31`) | Plain text **có timestamp**: `2026-08-05 10:00:00,123 [INFO] app.services.gdrive_watch_service: <message>` |

⚠️ **Lưu ý tên `<logger>` trong 3 container plain-text**: mỗi container chạy bằng `python -m app.workers.xxx` → **chính module đó** (`ingest_worker.py`, `file_watcher.py`, `scheduler.py`) có `__name__ == "__main__"` (quy tắc chuẩn Python khi chạy trực tiếp), nên log do **chính nó** phát ra hiện `INFO:__main__:<message>`, **không phải** `INFO:app.workers.ingest_worker:<message>` (hay `app.workers.file_watcher`/`app.workers.scheduler`) như tên file gợi ý. Ngược lại, mọi module khác được **import vào** (`app.clients.kafka_client`, `app.services.parser_service`, `app.services.gdrive_change_detector`...) vẫn giữ nguyên tên đầy đủ vì chúng không phải file được chạy trực tiếp. Ví dụ log thật trên terminal:
```
INFO:__main__:Watcher phát event [created] manual/bao_cao.pdf
INFO:app.clients.kafka_client:Đã gửi message vào topic 'document-file-events' [partition=0, offset=57]
INFO:__main__:Nạp 'manual/bao_cao.pdf' xong [action=created, chunks=12, offset=57]
```

### 2.5 Log lõi dùng chung cho MỌI nguồn (viết 1 lần — các TC ở mục 3 chỉ trỏ lại)

**Bước "Publish vào Kafka"** — `kafka_client.py:123-131` (đã bổ sung `source`/`job_id`), container = nơi phát hiện (file-watcher/scheduler/webhook-receiver tuỳ nguồn):
```
INFO:app.clients.kafka_client:Đã gửi message vào topic 'document-file-events' [source=manual/bao_cao.pdf, job_id=-, key=<doc_id>, partition=0, offset=57]
```
`job_id=-` khi event không thuộc job nào (phần lớn trường hợp: file-watcher, webhook, poll) — chỉ khác `-` khi phát qua `/ingest/run`/`/ingest/upload` auto_run (xem mục 2.6).

**Bước "Bắt đầu đọc/parse"** — `ingest_worker.py:127-131` (đã bổ sung), container = `ingest-worker`, chạy cho MỌI connector (in ra ngay khi consume message, trước khi tải/đọc file thật):
```
INFO:__main__:Bắt đầu đọc/parse 'manual/bao_cao.pdf' [connector=local]
```

**Bước "Parse xong"** — `ingest_pipeline.py:71` (đã bổ sung), container = `ingest-worker`:
```
INFO:app.services.ingest_pipeline:[parse] 'manual/bao_cao.pdf': đã đọc xong (18342 ký tự), bắt đầu dedup/chunk
```

**Bước "Chunk xong"** — `ingest_pipeline.py:63` gọi từ `_step("chunking", ...)` (đã bổ sung phần log, message giữ nguyên như cũ gửi cho Dashboard), container = `ingest-worker`:
```
INFO:app.services.ingest_pipeline:[chunking] 'manual/bao_cao.pdf': Đã cắt 12 chunks
```

**Bước "Bắt đầu embedding"** — `ingest_pipeline.py:63` gọi từ `_step("embedding", ...)` (đã bổ sung phần log), container = `ingest-worker`:
```
INFO:app.services.ingest_pipeline:[embedding] 'manual/bao_cao.pdf': Đang nhúng vector 12 chunks
```
Ngay sau dòng này là nhịp tim `httpx` (không phải log nghiệp vụ, đã có sẵn từ trước, KHÔNG do chúng tôi thêm) — thư viện `httpx` (client gọi Ollama trong `ollama_client.py`) tự log mỗi request ở mức INFO, KHÔNG bị tắt tiếng như `aiokafka` — container = `ingest-worker`:
```
INFO:httpx:HTTP Request: POST http://ollama:11434/api/embed "HTTP/1.1 200 OK"
```
Số dòng lặp lại theo số batch (`EMBED_BATCH_SIZE=64` mặc định — file 699 chunks ra ~11 dòng), không nêu tên file — chỉ là tín hiệu "đang embed, chưa treo".

**Bước "Ghi Qdrant xong"** — `ingest_pipeline.py:63` gọi từ `_step("indexing", ...)` (đã bổ sung phần log), container = `ingest-worker`:
```
INFO:app.services.ingest_pipeline:[indexing] 'manual/bao_cao.pdf': Đã ghi 12 điểm vào Qdrant
```

**Bước "Kết quả cuối"** — `ingest_worker.py:575-581`, container = **`ingest-worker`** (LUÔN LUÔN ở đây, bất kể nguồn nào):
```
INFO:__main__:Nạp 'manual/bao_cao.pdf' xong [action=created, chunks=12, offset=57]
```
`action` là chìa khoá đọc kết quả:

| `action` | Ý nghĩa |
|---|---|
| `created` | File mới, đã tạo vector |
| `updated` | File đã có, nội dung đổi → cập nhật lại vector |
| `skipped_duplicate` | Nội dung không đổi so với lần nạp trước (cùng nguồn) → bỏ qua |
| `skipped_duplicate_content` | Trùng nội dung với file ở **nguồn khác** → gắn alias, không tạo vector mới |
| `skipped_empty` | File rỗng hoặc không đọc được nội dung |

**Lỗi/DLQ** — `ingest_worker.py:380` (retry), `:613`+`:677` (đẩy DLQ), container = `ingest-worker`. Chi tiết ở Phụ lục A.

### 2.6 Log "tạo job" của Redis + Kafka (chỉ áp dụng cho `POST /ingest/run`, `/ingest/upload` auto_run, `/ingest/gdrive`)

**Redis làm gì / Kafka làm gì / tương tác ra sao** — trước khi đọc log, cần hiểu 2 hạ tầng này KHÔNG nói chuyện trực tiếp với nhau:

- **Kafka** = hàng đợi sự kiện mang **công việc thật** (1 file cần xử lý) từ nơi phát hiện sang `ingest-worker`, đảm bảo at-least-once + retry + DLQ. Kafka **không biết khái niệm "job"** — nó chỉ vận chuyển từng `FileIngestEvent`; `job_id` chỉ là 1 field tuỳ chọn nằm TRONG payload JSON.
- **Redis** = nơi lưu **trạng thái tổng của 1 "job"** (`job:{job_id}` — status/docs_total/đếm kết quả) và **trạng thái từng file trong job** (`job_files:{job_id}`), cộng thêm khoá `ingest:lock:{folder}` chống 2 job chạy chồng lên cùng 1 folder.
- **Tương tác**: khi gọi `POST /ingest/run`, API **ghi vào Redis trước** (tạo job, khoá folder, đặt từng file `queued`), rồi **gửi kèm `job_id` qua Kafka payload** của từng file. `ingest-worker` (tiến trình khác, không chia sẻ bộ nhớ với API) đọc `job_id` ra từ message Kafka vừa nhận, dùng nó để **cập nhật ngược lại đúng job đó trong Redis** (`processing` → kết quả). Khi đủ `docs_total` file đã có kết quả, `ingest-worker` tự chuyển job sang `succeeded`/`failed` và nhả khoá folder. Event bắn rời không có `job_id` (webhook GDrive/Telegram, SQS S3, IMAP Email) vẫn xử lý bình thường qua Kafka, chỉ là không thuộc job nào để theo dõi tổng.

**Log mong đợi, container `api`** (tạo job — JSON format vì chạy trong tiến trình `api`):
```
{"timestamp": "...", "level": "INFO", "logger": "app.core.job_store", "message": "Job Redis '3fa85f64-...' đã tạo [retry_of=-]"}
{"timestamp": "...", "level": "INFO", "logger": "app.core.job_store", "message": "Job '3fa85f64-...': docs_total=3"}
{"timestamp": "...", "level": "INFO", "logger": "app.core.job_store", "message": "Job '3fa85f64-...' chuyển trạng thái → 'running' [OK]"}
{"timestamp": "...", "level": "INFO", "logger": "app.core.job_store", "message": "[job:3fa85f64-...] 'manual/bao_cao.pdf' → queued"}
{"timestamp": "...", "level": "INFO", "logger": "app.clients.kafka_client", "message": "Đã gửi message vào topic 'document-file-events' [source=manual/bao_cao.pdf, job_id=3fa85f64-..., key=<doc_id>, partition=0, offset=57]"}
```
(`job_store.py` — `create_job`, `set_docs_total`, `update_job_status`, `set_file_status`; `kafka_client.py:123-131` — dòng Kafka giờ **đã có tên file + job_id**, khác mục 2.5 ở trên vốn không có.)

**Log mong đợi, container `ingest-worker`** (nhận + cập nhật ngược lại job — plain text, logger `__main__`/`app.core.job_store` tuỳ nơi):
```
INFO:app.core.job_store:[job:3fa85f64-...] 'manual/bao_cao.pdf' → processing
INFO:app.core.job_store:[job:3fa85f64-...] 'manual/bao_cao.pdf' → processed
INFO:app.core.job_store:Job '3fa85f64-...' chuyển trạng thái → 'succeeded' [OK]
```
Dòng cuối (`succeeded`/`failed`) chỉ xuất hiện **1 lần cho cả job**, do file cuối cùng đạt đủ `docs_total` kích hoạt (`increment_and_maybe_finalize`) — không phải do từng file riêng lẻ.

⚠️ **Lưu ý phạm vi**: mục này CHỈ áp dụng khi ingest đi qua 1 "job" (`POST /ingest/run`, `/ingest/upload?auto_run=true`, `/ingest/gdrive`). Với 4/5 nguồn còn lại test ở mục 3 (GDrive stream/webhook, Email, S3, Telegram) — các event do watcher/webhook tự phát **không có `job_id`** (`job_id=None`) nên sẽ **không thấy** các dòng `job_store` này, chỉ dòng Kafka publish có `job_id=-`. Chỉ TC-1 (Inbox, nếu kích hoạt qua `/ingest/upload?auto_run=true` thay vì copy file thẳng vào thư mục) và test batch qua `/ingest/run` mới thấy đủ chuỗi log job này.

**Lỗi tạo job** — container `api`:
```
WARNING:app.services.ingestion_dispatch:Job '<job_id>' bị từ chối — folder '/app/data/inbox' đang có job khác chạy (lock bị chiếm).
ERROR:app.services.ingestion_dispatch:Job '<job_id>' thất bại khi phát event vào Kafka: <lỗi>
```

---

## 3. Test Case Theo Từng Nguồn

> Mỗi TC dưới đây chỉ mô tả phần **khác biệt** của nguồn đó (cách kích hoạt + log phát hiện). Các bước "Publish Kafka", "Parse/Chunk/Embedding/Indexing" và "Kết quả cuối" **luôn giống hệt mục 2.5** (chạy ở `ingest-worker`, không phụ thuộc nguồn) — không lặp lại, chỉ TC-1 có ví dụ đầy đủ minh hoạ.

### TC-1 — Inbox (Upload thủ công)

**Mục tiêu**: xác nhận file thả vào `data/inbox/manual/` (hoặc upload qua UI/API) được nạp tự động, không cần thao tác thêm.

**Điều kiện tiên quyết**: không có — chạy được ngay sau `make up`.

**Các bước:**
1. `cp bao_cao_test.pdf data/inbox/manual/` — **hoặc** dùng nút "Tải lên" ở Dashboard Tab 3 "Quản Lý File" — **hoặc**:
   ```bash
   curl -F "files=@bao_cao_test.pdf" "http://localhost:8000/ingest/upload?auto_run=true"
   ```

⚠️ Chỉ nhánh `curl .../ingest/upload?auto_run=true` (hoặc nút "Tải lên" trên Dashboard) đi qua Kafka theo đường **có job** (`POST /ingest/upload` → `start_batch_ingestion`) — sẽ thấy thêm log tạo job ở container `api` (xem mục 2.6). Nhánh `cp` file thẳng vào thư mục thì `file-watcher` tự phát hiện, **không tạo job** (`job_id=None`) — chỉ có log ở mục dưới đây, không có log mục 2.6.

**Lệnh xem log** (mở terminal, chạy trước khi thả file ở bước trên; thêm `api` vào lệnh nếu test qua nhánh `curl .../upload`):
```bash
docker compose logs -f --tail=50 file-watcher ingest-worker | grep --line-buffered -i "bao_cao_test.pdf"
```

**Log mong đợi (theo đúng thứ tự, container `file-watcher` → `ingest-worker`):**
```
# container: file-watcher
INFO:__main__:Watcher phát event [created] manual/bao_cao_test.pdf
INFO:app.clients.kafka_client:Đã gửi message vào topic 'document-file-events' [partition=0, offset=57]

# container: ingest-worker
INFO:__main__:Bắt đầu đọc/parse 'manual/bao_cao_test.pdf' [connector=local]
INFO:app.services.parser_service:'bao_cao_test.pdf': dùng pymupdf4llm (cỡ chữ) để nhận diện tiêu đề PDF
INFO:app.services.ingest_pipeline:[parse] 'manual/bao_cao_test.pdf': đã đọc xong (18342 ký tự), bắt đầu dedup/chunk
INFO:app.services.ingest_pipeline:[chunking] 'manual/bao_cao_test.pdf': Đã cắt N chunks
INFO:app.services.ingest_pipeline:[embedding] 'manual/bao_cao_test.pdf': Đang nhúng vector N chunks
INFO:httpx:HTTP Request: POST http://ollama:11434/api/embed "HTTP/1.1 200 OK"
INFO:httpx:HTTP Request: POST http://ollama:11434/api/embed "HTTP/1.1 200 OK"
INFO:app.services.ingest_pipeline:[indexing] 'manual/bao_cao_test.pdf': Đã ghi N điểm vào Qdrant
INFO:__main__:Nạp 'manual/bao_cao_test.pdf' xong [action=created, chunks=N, offset=57]
```
(`file_watcher.py:108` — debounce mặc định `WATCH_DEBOUNCE_SECONDS=2.0`, có thể mất 1-2s mới thấy dòng đầu. Dòng `parser_service` chỉ xuất hiện với PDF; số dòng `httpx` tuỳ số chunk — xem mục 2.5. Các dòng `[parse]/[chunking]/[embedding]/[indexing]` là log **đã bổ sung thêm** trong buổi làm việc này, xem ghi chú mục 2.2.)

**Xác nhận qua Dashboard**: Tab 1 — node "Inbox" sáng lên, đếm 1 file đi qua các bước tới "Qdrant DB".

**Xác nhận cuối:**
```bash
curl "http://localhost:8000/search?q=MA_TEST_INGESTION_20260805"
```
→ kỳ vọng thấy kết quả có `"source_file": "manual/bao_cao_test.pdf"`.

**Dọn dẹp:** `curl -X DELETE "http://localhost:8000/ingest/files?source=manual/bao_cao_test.pdf&password=<ADMIN_PASSWORD>"`

- [ ] Pass  - [ ] Fail — Ghi chú: ___________________________

---

### TC-2 — Google Drive

**Mục tiêu**: xác nhận file thả vào Drive được nạp qua **2 cơ chế song song** — webhook real-time (chính) và poll định kỳ (lưới an toàn).

**Điều kiện tiên quyết**: `GDRIVE_ENABLED=true`, `GDRIVE_FOLDER_ID` trỏ đúng thư mục, credential JSON hợp lệ. Kiểm tra kênh webhook đã đăng ký:
```bash
make logs-scheduler   # tìm dòng "GDriveWatch: đăng ký kênh OK [channel=..., ...]"
```
Nếu chưa thấy, đợi `tunnel-registrar` dò xong URL public (`make logs-tunnel` → dòng `"TunnelRegistrar: URL public mới → '...'"`) rồi scheduler tự đăng ký lại.

**Các bước**: mở Google Drive thật (folder `GDRIVE_FOLDER_ID`), thả `bao_cao_test.pdf` vào.

**Lệnh xem log** (gộp cả 2 nhánh — webhook lẫn poll fallback — trong cùng 1 terminal):
```bash
docker compose logs -f --tail=50 webhook-receiver scheduler ingest-worker | grep --line-buffered -i "bao_cao_test.pdf\|notification\|Detector phát"
```

**Nhánh A — Webhook (thường về trong vài giây), container `webhook-receiver`:**
```
2026-08-05 10:00:00,100 [INFO] app.api.routes.webhooks: Webhook GDrive: nhận notification [channel=xxx, state=change] → xử lý nền.
2026-08-05 10:00:00,850 [INFO] app.services.gdrive_watch_service: GDriveWatch: xử lý notification xong (changed=1, removed=0).
```
⚠️ Dòng "xử lý xong" chỉ báo **số lượng**, không nêu tên file — tên file chỉ xuất hiện ở log Kafka publish (mục 2.5) và log kết quả cuối ở `ingest-worker`.

**Nhánh B — Poll fallback (nếu webhook lỗi/tắt, tối đa `GDRIVE_POLL_FALLBACK_SECONDS=300`s), container `scheduler`:**
```
INFO:app.services.gdrive_change_detector:Detector phát CREATED gdrive/bao_cao_test.pdf [set in_flight]
```
(`gdrive_change_detector.py:267`)

Sau đó **luôn luôn** thấy ở `ingest-worker`:
```
INFO:__main__:Nạp 'gdrive/bao_cao_test.pdf' xong [action=created, chunks=N, offset=...]
```

⚠️ **Lưu ý dedup GDrive**: nếu thả lại đúng file không đổi trong lúc poll đang chạy, hệ thống bỏ qua **hoàn toàn im lặng** (Redis `gdrive:seen` khớp) — sẽ **không thấy log nào cả**, kể cả log "Detector phát...". Đây là hành vi đúng, không phải lỗi.

**Xác nhận qua Dashboard**: Tab 4 dòng "GDrive" hiện thời gian báo cáo cuối (`timeAgo`) cập nhật; Tab 1 node "Google Drive" sáng.

**Xác nhận cuối:** `curl "http://localhost:8000/search?q=MA_TEST_INGESTION_20260805"` → `"source_file": "gdrive/bao_cao_test.pdf"`.

- [ ] Pass  - [ ] Fail — Ghi chú: ___________________________

---

### TC-3 — Email (IMAP IDLE)

**Mục tiêu**: xác nhận email có đính kèm được nạp real-time qua IMAP IDLE (không phải cron poll).

**Điều kiện tiên quyết**: `EMAIL_ENABLED=true`, `EMAIL_IMAP_USERNAME`/`EMAIL_IMAP_APP_PASSWORD` hợp lệ.

**⚠️ Gotcha quan trọng**: tiêu đề email **BẮT BUỘC chứa marker** `EMAIL_SUBJECT_MARKER` (mặc định `INGEST`), vd tiêu đề `"[INGEST] Báo cáo test"`. Thiếu marker → email bị bỏ qua **âm thầm** (chỉ có DEBUG log, mặc định không hiện): `"EmailWatch: bỏ qua mail '%s' (thiếu marker...)"` (`email_watch_service.py:277`).

**Các bước**: gửi email tới hộp thư cấu hình, tiêu đề `"[INGEST] Test ingestion"`, đính kèm `bao_cao_test.pdf`.

**Lệnh xem log:**
```bash
docker compose logs -f --tail=50 scheduler ingest-worker | grep --line-buffered -i "EmailWatch\|bao_cao_test.pdf"
```

**Log mong đợi, container `scheduler`:**
```
INFO:app.services.email_watch_service:EmailWatch phát CREATED email/1234/bao_cao_test.pdf
INFO:app.clients.kafka_client:Đã gửi message vào topic 'document-file-events' [partition=0, offset=...]
```
(`email_watch_service.py:332` — `1234` là UID email, do IMAP server cấp)

Sau đó ở `ingest-worker`:
```
INFO:__main__:Nạp 'email/1234/bao_cao_test.pdf' xong [action=created, chunks=N, offset=...]
```

**Khác biệt so với GDrive**: nếu gửi lại đúng Message-ID (SMTP retry hoặc rule tự copy-về-INBOX), Email **CÓ log rõ ràng** báo skip (khác GDrive im lặng):
```
INFO:app.services.email_watch_service:EmailWatch: bỏ qua mail trùng Message-ID '<...>' (uid=1234) — đã xử lý trước đó (SMTP retry hoặc rule tự copy-về-INBOX).
```

**Xác nhận cuối:** `curl "http://localhost:8000/search?q=MA_TEST_INGESTION_20260805"` → `"source_file": "email/1234/bao_cao_test.pdf"`.

- [ ] Pass  - [ ] Fail — Ghi chú: ___________________________

---

### TC-4 — AWS S3 / LocalStack

**Mục tiêu**: xác nhận file đưa vào S3 bucket (giả lập LocalStack) được nạp real-time qua S3 Event Notification → SQS long-poll.

**Điều kiện tiên quyết**: `S3_ENABLED=true` (mặc định trong `.env.example`), container `localstack` đang chạy (`make ps`).

**Các bước** — dùng lệnh có sẵn trong Makefile, không cần cài AWS CLI thật:
```bash
make s3-seed FILE=data/inbox/bao_cao_test.pdf
```
(`Makefile:212-214` — tự `docker cp` file vào container LocalStack rồi `awslocal s3 cp` lên bucket `S3_BUCKET_NAME=documents`)

**Lệnh xem log** (lệnh có sẵn, gộp `localstack` + `scheduler` + `ingest-worker`):
```bash
make logs-s3
```

**Log mong đợi, container `scheduler`:**
```
INFO:app.services.s3_watch_service:S3Watch phát created s3/bao_cao_test.pdf
INFO:app.clients.kafka_client:Đã gửi message vào topic 'document-file-events' [partition=0, offset=...]
```
(`s3_watch_service.py:112` — long-poll SQS `WaitTimeSeconds=S3_SQS_WAIT_SECONDS=20`, nên có thể mất tới ~20s mới thấy dòng này nếu vừa lỡ 1 nhịp poll)

Sau đó ở `ingest-worker`:
```
INFO:__main__:Nạp 's3/bao_cao_test.pdf' xong [action=created, chunks=N, offset=...]
```

**Lưu ý**: S3 **không có** cơ chế dedup ở tầng phát hiện (không giống `gdrive:seen`) — mỗi SQS message tự nó đã là 1 sự kiện cụ thể. Việc chống trùng hoàn toàn dựa vào `content_hash` chung ở bước Kết quả cuối (`action=skipped_duplicate`).

**Xác nhận cuối:** `curl "http://localhost:8000/search?q=MA_TEST_INGESTION_20260805"` → `"source_file": "s3/bao_cao_test.pdf"`.

- [ ] Pass  - [ ] Fail — Ghi chú: ___________________________

---

### TC-5 — Telegram Bot

**Mục tiêu**: xác nhận file gửi qua chat Telegram được nạp real-time qua webhook, kèm bot phản hồi 2 chiều trong chat.

**Điều kiện tiên quyết**: `TELEGRAM_WEBHOOK_ENABLED=true`, `TELEGRAM_BOT_TOKEN` hợp lệ. Kiểm tra webhook đã đăng ký:
```bash
make logs-scheduler   # tìm dòng "Scheduler: webhook Telegram sẵn sàng (...)"
make logs-tunnel      # tìm dòng "TelegramWatch: đăng ký webhook OK [url=...]"
```

**Các bước**: mở chat với bot trên Telegram, gửi file `bao_cao_test.pdf` (dạng Document, không phải ảnh nén).

**Lệnh xem log:**
```bash
docker compose logs -f --tail=50 webhook-receiver ingest-worker | grep --line-buffered -i "TelegramWatch\|bao_cao_test.pdf"
```

**Log mong đợi, container `webhook-receiver`** (⚠️ khác GDrive — route Telegram **không log dòng "nhận update"** trước khi xử lý, log đầu tiên thấy được đã là log phát hiện):
```
2026-08-05 10:05:00,200 [INFO] app.services.telegram_watch_service: TelegramWatch phát CREATED telegram/987654321/bao_cao_test.pdf
2026-08-05 10:05:00,210 [INFO] app.clients.kafka_client: Đã gửi message vào topic 'document-file-events' [partition=0, offset=...]
```
(`telegram_watch_service.py:237` — `987654321` là `chat_id`)

Sau đó ở `ingest-worker`:
```
INFO:__main__:Nạp 'telegram/987654321/bao_cao_test.pdf' xong [action=created, chunks=N, offset=...]
```

**Xác nhận qua chat**: bot tự động phản hồi tin nhắn xác nhận nạp xong ngay trong chat Telegram (không cần mở terminal) — đây là điểm khác biệt so với 4 nguồn còn lại.

**Lưu ý**: Telegram **không có** cơ chế dedup ở tầng phát hiện (giống S3) — mọi update có file hợp lệ đều vô điều kiện phát sự kiện; chống trùng dựa vào `content_hash` chung.

**Xác nhận cuối:** `curl "http://localhost:8000/search?q=MA_TEST_INGESTION_20260805"` → `"source_file": "telegram/987654321/bao_cao_test.pdf"`.

- [ ] Pass  - [ ] Fail — Ghi chú: ___________________________

---

## Phụ Lục A — Troubleshooting / Tình Huống Thường Gặp

| Tình huống | Log nhận diện | File:line | Container |
|---|---|---|---|
| PDF bản scan, không có text layer → tự OCR | `"'<file>' không có text layer hoặc bị lỗi font/rác chữ → thử OCR"` | `parser_service.py:190-193` | `ingest-worker` |
| Ollama tạm lỗi/timeout, đang retry (embedding) | `"Ollama API timeout/error (...) at /api/embed, retrying 1/5 in 1s..."` | `ollama_client.py:77-84` | `ingest-worker` |
| File xử lý lỗi tạm thời, đang thử lại (tối đa `INGEST_MAX_RETRIES=3`) | `"Xử lý '<file>' thất bại (lần 1/3): <lỗi>"` | `ingest_worker.py:380` | `ingest-worker` |
| File hỏng vĩnh viễn / hết retry → rơi DLQ | `"Đẩy '<file>' sang DLQ: <lỗi>"` rồi `"Đã chuyển message lỗi sang DLQ 'document-file-dlq'."` | `ingest_worker.py:613, 677` | `ingest-worker` |
| Xem danh sách file đã rơi DLQ | — | `GET /metrics/dlq?limit=50` | (gọi qua `api`) |
| Trùng nội dung với file ở nguồn khác → gắn alias, không tạo vector mới | `action=skipped_duplicate_content` trong log "Nạp xong"; chi tiết: `"delete_by_source: '<file>' còn chủ khác -> promote..."` (khi xoá 1 alias) | `qdrant_client.py:357-362` | `ingest-worker` / `api` |
| Chưa cấu hình `GDRIVE_FOLDER_ID` | `"GDRIVE_FOLDER_ID chưa cấu hình → bỏ qua detect."` | `gdrive_change_detector.py:132` | `scheduler` |
| Thiếu credential Service Account GDrive | `"GDriveWatch: không tìm thấy credentials (file '...' hoặc biến env)."` | `gdrive_watch_service.py:107` | `scheduler` |
| Chưa set `TELEGRAM_BOT_TOKEN` | `"TelegramWatch: thiếu TELEGRAM_BOT_TOKEN, không đăng ký được webhook."` | `telegram_watch_service.py:75` | `scheduler` |
| Chưa có URL tunnel public (webhook GDrive/Telegram) | `"...chưa có URL webhook (Redis/ENV trống) — chờ tunnel_registrar dò URL."` | `gdrive_watch_service.py:197`, `telegram_watch_service.py:81` | `scheduler` |
| Quên bật đủ profile khi chạy `docker compose` thủ công | Không thấy container `webhook-receiver`/`cloudflared`/`tunnel-registrar`/`localstack` trong `docker compose ps` | — | — |
| Email thiếu marker tiêu đề | `"EmailWatch: bỏ qua mail '<subject>' (thiếu marker 'INGEST' trong tiêu đề)..."` (DEBUG — cần đổi log level để thấy) | `email_watch_service.py:277` | `scheduler` |

---

## Phụ Lục B — Bảng Tra Cứu Log Đầy Đủ Theo Stage

| # | Stage | Log tiêu biểu | Level | Container |
|---|---|---|---|---|
| 0 | Tạo job (chỉ khi có `job_id` — mục 2.6) | `"Job Redis '%s' đã tạo [retry_of=%s]"`, `"...: docs_total=%d"`, `"...chuyển trạng thái → 'running'..."`, `"[job:%s] '%s' → queued"` (đã bổ sung) | INFO | `api` |
| 1 | Nhận file / phát hiện | Riêng theo nguồn — xem mục 3 | INFO | tuỳ nguồn (mục 3) |
| 2 | Publish vào Kafka | `"Đã gửi message vào topic '%s' [source=%s, job_id=%s, key=%s, partition=%s, offset=%s]"` (đã bổ sung `source`/`job_id`) | INFO | nơi phát hiện |
| 3 | Worker consume | `"IngestWorker khởi chạy [topic=..., group=..., concurrency=4]"` (1 lần lúc start); **không có log nào khi bắt đầu xử lý 1 message cụ thể** | INFO | `ingest-worker` |
| 4 | Bắt đầu đọc/parse | `"Bắt đầu đọc/parse '%s' [connector=%s]"` (đã bổ sung) + chỉ log OCR/lỗi parse nếu có (Phụ lục A) | INFO/WARNING | `ingest-worker` |
| 4b | Parse xong | `"[parse] '%s': đã đọc xong (%d ký tự), bắt đầu dedup/chunk"` (đã bổ sung) | INFO | `ingest-worker` |
| 5 | Dedup check (content_hash) | **Không có log riêng** — chỉ suy ra được qua `action` ở Stage 9 (đây vẫn là bước im lặng, không nằm trong phần đã bổ sung log) | — | — |
| 6 | Chunking | `"[chunking] '%s': Đã cắt %d chunks"` (đã bổ sung; trước đây hoàn toàn im lặng trừ `print()` cảnh báo hiếm khi `CHUNK_STRATEGY=semantic` lỗi NLTK) | INFO | `ingest-worker` |
| 7 | Embedding (Ollama) | `"[embedding] '%s': Đang nhúng vector %d chunks"` (đã bổ sung, 1 dòng/file) + nhịp `INFO:httpx:HTTP Request: POST .../api/embed "200 OK"` (có sẵn, 1 dòng/batch) + `WARNING` khi Ollama lỗi/timeout đang retry | INFO/WARNING | `ingest-worker` |
| 8 | Upsert Qdrant | `"[indexing] '%s': Đã ghi %d điểm vào Qdrant"` (đã bổ sung; trước đây im lặng hoàn toàn khi thành công) | INFO | `ingest-worker` |
| 9 | Kết quả cuối | `"Nạp '%s' xong [action=%s, chunks=%s, offset=%s]"` | INFO | `ingest-worker` |
| 9b | Lỗi/DLQ | `"Đẩy '%s' sang DLQ: %s"` | ERROR | `ingest-worker` |
| 9c | Cập nhật job ngược lại Redis (chỉ khi có `job_id` — mục 2.6) | `"[job:%s] '%s' → processing"`, `"[job:%s] '%s' → %s"` (kết quả), `"...chuyển trạng thái → 'succeeded'/'failed'..."` (chỉ 1 lần/job, khi đủ `docs_total`) (đã bổ sung) | INFO | `ingest-worker` |

**Ghi nhớ**: sau khi bổ sung log ở `ingest_worker.py`/`ingest_pipeline.py` (buổi làm việc này), chỉ còn đúng 1 bước hoàn toàn im lặng trên terminal là **Dedup check** (Stage 5) — kết quả của nó chỉ suy ra được gián tiếp qua `action` ở dòng log cuối (Stage 9). Muốn thấy bước "queued" (chờ tới lượt xử lý) theo thời gian thực, vẫn phải dùng Dashboard Tab 1 (mục 2.2) — bước này không có trong Stage 4-9 vì nó xảy ra TRƯỚC khi log Stage 4 chạy.

---

## Bảng Tổng Kết Kết Quả Test

| Nguồn | Người test | Ngày test | Kết quả | Ghi chú |
|---|---|---|---|---|
| TC-1 Inbox | | | ☐ Pass ☐ Fail | |
| TC-2 Google Drive | | | ☐ Pass ☐ Fail | |
| TC-3 Email | | | ☐ Pass ☐ Fail | |
| TC-4 S3 | | | ☐ Pass ☐ Fail | |
| TC-5 Telegram | | | ☐ Pass ☐ Fail | |


# --- Source: multi_source_ingestion_guide.md ---

# Hướng Dẫn Vận Hành & Xem Log 5 Nguồn Ingestion (Multi-Source Ingestion Guide)

Tài liệu này hướng dẫn chi tiết cách khởi động, sử dụng, công nghệ Real-Time và lệnh xem log chuyên biệt cho từng nguồn trong hệ thống **Document Ingestion Pipeline**.

---

## 👥 Hướng Dẫn Nhanh Dành Cho Đồng Nghiệp / Bạn Bè (Quick User Guide)

### 🤖 Nạp Tài Liệu Qua Telegram Bot (Dễ nhất - Ai cũng dùng được)
1. Bấm vào đường link mở ô chat với Bot: **[https://t.me/hieu_doc_ingest_bot](https://t.me/hieu_doc_ingest_bot)** (Username: `@hieu_doc_ingest_bot`).
2. Kéo/thả hoặc gửi đính kèm bất kỳ file tài liệu `.docx`, `.pdf`, `.txt`, `.md` nào vào ô chat với Bot.
3. **Quy trình tự động xảy ra**:
   * Hệ thống tự động tải và lưu bản sao file gốc trên đĩa server tại `data/telegram/<chat_id>/`.
   * Tự động cắt chunk, tạo vector embedding và nạp vào **Qdrant Vector DB**.
   * **Bot tự động nhắn tin phản hồi ngay lập tức**: *"Dạ em đã nạp xong file '...' vào tri thức AI rồi ạ!"*.

### 🔑 Dành Cho Developer Tự Host Máy Cá Nhân (Mỗi người 1 Bot riêng):
Nếu các bạn trong nhóm tự clone code và host riêng trên máy tính cá nhân, hãy tự tạo Bot riêng qua Telegram để không bị xung đột Webhook:
1. Mở Telegram, chat với **`@BotFather`** ➔ gõ `/newbot` để tạo con Bot mới của bạn.
2. Sao chép chuỗi **API Token** do BotFather cấp.
3. Dán vào file `.env` trên máy cá nhân:
   ```env
   TELEGRAM_WEBHOOK_ENABLED=true
   TELEGRAM_BOT_TOKEN=chuoi_token_cua_ban_o_day
   ```
4. Bật hệ thống: `make up && make gdrive-tunnel-up`.

---

## ⚡ 1. Bảng Tổng Hợp Công Nghệ Real-Time Sử Dụng (Real-Time Tech Stack)

| Nguồn Ingestion | Công Nghệ Real-Time Sử Dụng | Giao Thức / Chuẩn Kỹ Thuật | Mô Tả Luồng Hoạt Động |
| :--- | :--- | :--- | :--- |
| **1. Local Upload** | `watchdog` (Linux Inotify) | Linux File System Events | Bắt sự kiện tạo/sửa file trực tiếp từ Kernel Linux |
| **2. S3 (LocalStack)** | `AWS S3 Event` + `AWS SQS` | S3 Event Notification -> SQS | S3 tự đẩy message vào Queue khi có file mới |
| **3. Google Drive** | `Google Drive API` + `Cloudflare Tunnel` | HTTP Webhook Push Notification | Google tự gọi HTTP POST Webhook về FastAPI khi có đổi file |
| **4. Telegram Bot** | `Telegram Bot API` + `Cloudflare Tunnel` | Telegram Webhook -> SendMessage API | Telegram gọi Webhook real-time + Bot nhắn phản hồi |
| **5. Email (Gmail)** | `IMAP IDLE Protocol` | RFC 2177 TCP Socket Push | Gmail server chủ động bắn tin nhắn qua Socket khi có thư mới |

---

## 🏗️ 2. Mô Hình Kiến Trúc Phân Tách 5 Thư Mục Lưu Trữ (Clean Architecture)

Tất cả 5 nguồn dữ liệu được lưu trữ phân tách thành 5 thư mục riêng biệt trong `data/` (nằm song song, không nested), tránh hoàn toàn xung đột với `file_watcher` và tối ưu hiệu năng:

```text
data/
├── inbox/                  <-- CHỈ dành riêng cho Local File Watcher (Kéo thả tay từ máy local)
├── telegram/               <-- Lưu vĩnh viễn file gốc từ Telegram Bot theo chat_id
├── email/                  <-- Lưu vĩnh viễn file gốc đính kèm từ Email theo uid
├── gdrive/                 <-- Lưu vĩnh viễn bản sao file gốc từ Google Drive Stream
└── s3/                     <-- Lưu vĩnh viễn bản sao file gốc từ S3 (LocalStack)
```

---

## 🚀 3. Hướng Dẫn Khởi Động Hệ Thống Một-Chạm (One-Touch Startup)

### 🔹 Khởi động toàn bộ Stack 5 Nguồn Ingestion:
```bash
# Lệnh một-chạm duy nhất (Bật toàn bộ 12 dịch vụ: Qdrant, Ollama, API, Kafka, LocalStack S3, Webhook Cloudflare Tunnel)
make up
```

---

## 📥 4. Chi Tiết Vận Hành Từng Nguồn

### 📂 Nguồn 1: Local Upload (Kéo thả tay)
* **Cách dùng**: Copy hoặc thả trực tiếp file `.docx`, `.pdf`, `.txt` vào thư mục `data/inbox/`.
* **Cơ chế**: `file_watcher` tự động bắt sự kiện inotify và nạp vào Qdrant.

### ☁️ Nguồn 2: LocalStack S3
* **Cách dùng**: Dùng lệnh `make s3-seed` để nạp file thử nghiệm:
  ```bash
  make s3-seed FILE="data/inbox/demo_incremental.txt"
  ```
* **Lưu trữ**: File vừa được nạp vào S3 vừa tự động lưu bản sao tại `data/s3/`.

### 🌐 Nguồn 3: Google Drive Stream
* **Cách dùng**: Upload hoặc chỉnh sửa file `.docx` trực tiếp trên thư mục Google Drive đã liên kết.
* **Lưu trữ**: Hệ thống phát hiện thay đổi real-time qua Webhook, nạp vào Qdrant và tự động lưu bản sao tại `data/gdrive/`.

### 🤖 Nguồn 4: Telegram Bot
* **Link trực tiếp**: [https://t.me/hieu_doc_ingest_bot](https://t.me/hieu_doc_ingest_bot)
* **Cách dùng**: Mở Telegram, nhắn tin hoặc gửi đính kèm file `.docx`/`.pdf` cho Bot.
* **Phản hồi**: Bot tự động nhắn tin lại trên Telegram khi nạp xong, đồng thời lưu file gốc tại `data/telegram/<chat_id>/`.

### 📧 Nguồn 5: Email (Gmail)
* **Cách dùng**: Dùng bất kỳ email nào gửi tới địa chỉ Gmail đã cấu hình trong `.env`.
* **Điều kiện**: Tiêu đề Email bắt buộc chứa từ khóa **`INGEST`** (Ví dụ: `[INGEST] Báo cáo`).
* **Lưu trữ**: Tự động bóc file đính kèm lưu tại `data/email/` và nạp vào Qdrant.

---

## 🔍 5. Lệnh Xem Log Chuyên Biệt Cho Từng Nguồn (Phân Biệt Rõ Ràng)

Mở Cửa sổ Terminal và chạy các lệnh dưới đây để xem riêng log cho từng nguồn:

### 1️⃣ Xem log Nguồn Local Upload (`file_watcher`):
```bash
docker compose logs -f file_watcher
```

### 2️⃣ Xem log Nguồn LocalStack S3:
```bash
docker compose logs -f localstack scheduler ingest-worker | grep --line-buffered -iE "s3|sqs"
```

### 3️⃣ Xem log Nguồn Google Drive Stream:
```bash
docker compose logs -f scheduler ingest-worker | grep --line-buffered -iE "gdrive|rclone"
```

### 4️⃣ Xem log Nguồn Telegram Bot (Chuyên biệt):
```bash
docker compose logs -f scheduler ingest-worker | grep --line-buffered -i "telegram"
```

### 5️⃣ Xem log Nguồn Email IMAP (Chuyên biệt):
```bash
docker compose logs -f scheduler ingest-worker | grep --line-buffered -iE "email|imap"
```

---

## 🛠️ 6. Quản Lý & Bảo Trì

* **Khởi động lại các worker sau khi đổi `.env`**:
  ```bash
  docker compose restart scheduler ingest-worker
  ```
* **Làm sạch bộ nhớ Qdrant để nạp lại từ đầu**:
  ```bash
  make reindex
  ```
