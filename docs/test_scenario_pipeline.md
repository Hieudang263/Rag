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
