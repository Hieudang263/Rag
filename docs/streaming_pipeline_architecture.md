# Streaming Ingestion Pipeline — Kiến trúc AS-BUILT

> Tài liệu này mô tả **đúng hiện trạng code** trên nhánh `feature/streaming_pipeline` sau khi
> hoàn tất big-bang bỏ Celery + streaming ephemeral + song song. Nó **thay thế**
> [streaming_pipeline_plan.md](streaming_pipeline_plan.md) về mặt "hiện trạng" — file kia là
> bản kế hoạch ban đầu (dùng Google Drive Changes API), còn pipeline **thực tế được build**
> dùng cơ chế khác (rclone `lsjson`-diff). Xem mục 15 để biết chỗ khác biệt.
>
> Đối tượng đọc: dev onboard vào codebase, hoặc chính người viết code khi cần tra cứu lại sau
> vài tháng.

---

## 1. Tóm tắt điều hành

Ba trục thay đổi kiến trúc lớn nhất trong đợt này:

1. **Bỏ Celery hoàn toàn → Kafka-native workers.** Không còn `celery_app.py`, `tasks/*.py`,
   Beat schedule, hay Flower. Thay bằng 3 tiến trình asyncio thuần: `IngestWorker`,
   `FileWatcher`, `Scheduler` — mỗi cái là 1 container riêng, giao tiếp qua Kafka + Redis.
2. **Ephemeral streaming từ Google Drive** (không mirror). Trước đây `rclone sync` tải **toàn
   bộ** folder Drive về đĩa `data/inbox/gdrive` — với corpus 1TB+ sẽ tràn đĩa. Giờ:
   `GDriveChangeDetector` chỉ đọc **metadata** (`rclone lsjson`), phát hiện file mới/đổi/xóa,
   rồi `IngestWorker` **tải TẠM đúng 1 file** đó (`rclone copyto` → temp), chunk → embed →
   upsert Qdrant → **xóa temp ngay**. Đĩa đỉnh ≈ *concurrency × file lớn nhất*, không phụ thuộc
   tổng dung lượng corpus.
3. **Song song thật trong 1 worker** (semaphore N=4, khớp `OLLAMA_NUM_PARALLEL` — Ollama giờ
   chạy GPU). Một worker process xử lý tối đa N file cùng lúc thay vì tuần tự, và **commit
   Kafka offset theo batch** (không phải per-message) để giữ đúng bán at-least-once khi các
   file hoàn tất lệch thứ tự.

Toàn bộ nghiệp vụ lõi (parse/OCR, chunking, embedding, deterministic point-id, RAG) **không đổi**
— chỉ đổi *cách kích hoạt* và *cách chuyển dữ liệu* tới nó.

---

## 2. Động lực (vì sao đổi)

| Vấn đề cũ | Hệ quả |
| --- | --- |
| `rclone sync` mirror **cả folder** Drive về đĩa | 1TB+ dữ liệu → tràn đĩa container/host |
| Trigger theo lịch Celery Beat (30 phút) | Độ trễ tới 30' trước khi file mới được thấy |
| 1 Kafka event = "nạp cả folder" → `FolderReader.read_all()` | Nạp toàn bộ nội dung folder vào RAM mỗi lần → OOM khi corpus lớn |
| Celery + Flower + Redis result backend | Thêm tầng vận hành nặng (broker, beat, flower UI) chỉ để làm việc mà asyncio + Kafka làm được gọn hơn |
| Ollama chạy CPU, xử lý tuần tự từng file | Không tận dụng được GPU vừa bật, throughput thấp |

---

## 3. Bản đồ AS-IS → AS-BUILT

### Thêm mới
| File | Vai trò |
| --- | --- |
| `src/app/services/gdrive_change_detector.py` | Phát hiện thay đổi Drive bằng `lsjson`-diff, KHÔNG tải nội dung |
| `src/app/services/ingestion_dispatch.py` | Logic dùng chung: tạo job + phát per-file event (dùng bởi `/ingest/run` và `/jobs/{id}/retry`) |
| `src/app/workers/file_watcher.py` | inotify trên `data/inbox` (nhánh watcher local) → phát event per-file |
| `src/app/workers/ingest_worker.py` | Consumer Kafka per-file, thay `tasks/ingest.py` (Celery task) |
| `src/app/workers/scheduler.py` | Thay Celery Beat: vòng lặp gdrive-sync + RAG Triad eval |
| `src/app/schemas/streaming.py` | `FileIngestEvent` — schema event 1-file (có field `remote_ref`) |

### Xóa
| File/thư mục | Lý do |
| --- | --- |
| `src/app/core/celery_app.py` | Không còn Celery |
| `src/app/tasks/{evaluation,gdrive_task,ingest}.py` | Logic dồn về `services/` + `workers/` thuần asyncio |
| `src/app/services/kafka_consumer.py`, `services/tasks.py` | Thay bằng `IngestWorker` |
| `flower_custom/` (toàn bộ) | Flower là UI riêng cho Celery — không giám sát được worker Kafka |

### Đổi tên
| Cũ | Mới |
| --- | --- |
| `src/app/tasks/__init__.py` | `src/app/workers/__init__.py` |

### Sửa quan trọng
- `core/config.py` — thêm `ingest_max_concurrency`, `gdrive_stream_mode`, `gdrive_temp_dir`,
  `gdrive_sync_interval_seconds`, `kafka_topic_file_events/dlq`, `ingest_consumer_group`,
  `ingest_max_retries`, `embed_batch_size`, `watch_debounce_seconds`.
- `docker-compose.yml` — bỏ service `flower`; thêm `ingest-worker`, `file-watcher`, `scheduler`;
  Ollama bật GPU; 3-network model (`frontend`/`backend`/`ragnet`).
- `services/reader_service.py` — thêm `read_one()` (đọc đúng 1 file) và `list_sources()`
  (enumerate không đọc nội dung) bên cạnh `read_all()` cũ.
- `services/ingest_pipeline.py` — giữ nguyên `process_document_file()` làm lõi tái dùng
  (không đổi logic dedup/chunk/embed/upsert).

---

## 4. Kiến trúc tổng thể

```mermaid
flowchart TB
  subgraph sources["3 nguồn phát event (đều ghi vào CÙNG 1 topic)"]
    direction TB
    sch["Scheduler<br/>(vòng lặp mỗi GDRIVE_SYNC_INTERVAL_SECONDS=20s)"]
    det["GDriveChangeDetector<br/>rclone lsjson-diff (metadata only)"]
    fw["FileWatcher<br/>inotify data/inbox (watchdog)"]
    api["POST /ingest/run · /ingest/gdrive · /ingest/event<br/>· /jobs/{id}/retry"]
  end

  sch -->|"gọi mỗi vòng"| det
  det -->|"emit-then-mark<br/>(Kafka trước, Redis sau)"| topic
  fw -->|"debounce rồi emit"| topic
  api -->|"enumerate + emit"| topic

  topic(["Kafka: document-file-events<br/>key = doc_id (giữ thứ tự per-file)"])

  topic --> worker["IngestWorker<br/>getmany(max_records=N) → semaphore N → gather"]

  worker -->|"remote_ref? → rclone copyto tmp"| tmp[("temp dir<br/>(xóa ngay sau xử lý)")]
  worker -->|"process_document_file()"| qdrant[("Qdrant")]
  worker -->|"lỗi non-retryable / hết retry"| dlq(["Kafka: document-file-dlq"])
  worker -->|"cộng counter"| jobstore[("Redis: job:{id}<br/>(job_store)")]

  jobstore -.->|"GET /jobs, /jobs/{id}"| user["Người vận hành"]
```

---

## 5. Các thành phần

| Thành phần | File | Vai trò chính |
| --- | --- | --- |
| **Scheduler** | [workers/scheduler.py](../src/app/workers/scheduler.py) | Vòng lặp vô hạn: mỗi `GDRIVE_SYNC_INTERVAL_SECONDS` gọi `GDriveChangeDetector.compute_changes()` (stream mode) hoặc `rclone sync` mirror (fallback); song song đó chạy `_eval_loop` cho RAG Triad. |
| **GDriveChangeDetector** | [services/gdrive_change_detector.py](../src/app/services/gdrive_change_detector.py) | `rclone lsjson` lấy metadata (path/size/modtime/**md5**) → diff với Redis hash `gdrive:seen` → emit CREATED/REMOVED kèm `remote_ref`. |
| **FileWatcher** | [workers/file_watcher.py](../src/app/workers/file_watcher.py) | inotify trên `data/inbox` (đĩa thật) — bắt file do `rclone sync` mirror mode hoặc upload thủ công tạo ra; debounce `WATCH_DEBOUNCE_SECONDS`; quét bù lúc khởi động. |
| **IngestWorker** | [workers/ingest_worker.py](../src/app/workers/ingest_worker.py) | Consumer Kafka duy nhất xử lý mọi event: tải-tạm (nếu `remote_ref`) hoặc đọc trực tiếp, gọi `process_document_file`, retry + DLQ, cộng job counter, commit theo batch. |
| **ingestion_dispatch** | [services/ingestion_dispatch.py](../src/app/services/ingestion_dispatch.py) | Dùng chung cho `POST /ingest/run` và `POST /jobs/{id}/retry`: acquire folder lock → tạo job → `set_docs_total` → phát event từng file. |
| **job_store** | [core/job_store.py](../src/app/core/job_store.py) | State machine Lua trong Redis (`queued→running→succeeded/failed`), `increment_and_maybe_finalize` (HINCRBY atomic, an toàn khi nhiều worker cộng dồn song song), TTL 24h. |
| **FileIngestEvent** | [schemas/streaming.py](../src/app/schemas/streaming.py) | Schema Pydantic: `doc_id`, `source_path` (khóa logic Qdrant), `change_type`, `job_id`, và **`remote_ref`** (nếu có → worker biết phải tải-tạm từ đâu). |
| **process_document_file** | [services/ingest_pipeline.py](../src/app/services/ingest_pipeline.py) | Lõi nghiệp vụ KHÔNG đổi: dedup `content_hash` → `Chunker.split` → embed micro-batch (`EMBED_BATCH_SIZE`) → sparse BM25 → upsert Qdrant (named vectors dense+sparse). |

---

## 6. Luồng chi tiết per-file (Drive ephemeral — nhánh chính)

```mermaid
sequenceDiagram
  participant D as Scheduler+Detector
  participant K as Kafka (document-file-events)
  participant W as IngestWorker
  participant R as rclone (Drive)
  participant Q as Qdrant
  participant J as job_store (Redis)

  loop mỗi 20s
    D->>D: rclone lsjson -R --hash (metadata, KHÔNG tải file)
    D->>D: diff vs Redis "gdrive:seen"
    alt có thay đổi
      D->>J: create_job + set_docs_total(N)
      D->>K: send(FileIngestEvent{remote_ref, doc_id}) — EMIT trước
      D->>D: HSET gdrive:seen (mark SAU khi ack) — nếu crash giữa chừng, vòng sau re-emit
    end
  end

  W->>K: getmany(max_records=N)
  par xử lý song song (semaphore N)
    W->>R: rclone copyto <remote_ref> temp/<doc_id>/file (kèm --drive-root-folder-id)
    R-->>W: bytes ghi vào temp
    W->>W: FolderReader.read_one() → parse/OCR
    W->>Q: find_by_source() so content_hash
    alt content_hash trùng
      W->>W: skipped_duplicate (không re-embed)
    else khác/mới
      W->>W: chunk → embed batch → upsert (dense+sparse)
    end
    W->>W: xóa temp (finally — LUÔN chạy kể cả lỗi)
    W->>J: increment_and_maybe_finalize(job_id, result)
  end
  W->>K: commit offset (CHỈ khi TOÀN BỘ batch an toàn)
```

**Các bước bằng lời** (khớp code):

1. `GDriveChangeDetector._list_remote()` chạy `rclone lsjson -R --drive-root-folder-id <id>
   --drive-export-formats pdf,docx,xlsx,csv --files-only --hash` — trả JSON metadata, **không
   tải nội dung file**.
2. `compute_changes()` diff `{rel_path: md5}` hiện tại với Redis hash `gdrive:seen` → danh sách
   `changed` (mới hoặc md5 đổi) và `removed` (biến mất khỏi Drive).
3. `Scheduler._run_stream_cycle()`: nếu có thay đổi → tạo `job_id`, `job_store.set_docs_total()`
   **trước khi phát event** (tránh worker finalize sớm khi `docs_total` còn 0) → chuyển
   `running` → phát từng event.
4. **Emit-then-mark**: `emit_changed()`/`emit_removed()` gọi `kafka_producer.send_event()`
   (chờ ack) **trước**, rồi mới `HSET`/`HDEL` vào `gdrive:seen`. Nếu tiến trình chết giữa
   `send` và `HSET` → state chưa cập nhật → vòng poll kế tiếp coi file đó vẫn "changed" → phát
   lại. Không mất, tối đa xử lý lại 1 lần (idempotent).
5. `IngestWorker.run_forever()`: `consumer.getmany(max_records=ingest_max_concurrency)` kéo tối
   đa N message/lượt → tạo N task `_guarded()` (mỗi task bọc bởi `asyncio.Semaphore(N)`) →
   `asyncio.gather()`.
6. `_handle_created_modified()` thấy `event.remote_ref` khác `None` → gọi `_handle_remote()`:
   - Tạo `tmp_dir = GDRIVE_TEMP_DIR/<doc_id>` (namespace theo `doc_id` để N file song song
     không đụng file tạm của nhau).
   - `rclone copyto <remote_ref> <tmp>` kèm `--drive-root-folder-id` (bắt buộc — thiếu cờ này
     rclone tìm nhầm ở gốc My Drive mà Service Account không thấy → lỗi exit 3) và
     `--drive-export-formats` (cho Google Docs/Sheets xuất ra pdf/docx/xlsx).
   - `FolderReader(tmp_dir).read_one(tmp)` → parse/OCR như luồng cũ.
   - `_process_doc(event.source_path, ...)` — chú ý: **source dùng cho Qdrant là
     `event.source_path`** (khóa logic ổn định, vd `gdrive/sub/a.pdf`), **không phải** đường
     dẫn temp — giữ `find_by_source`/`delete_by_source` hoạt động đúng qua các lần re-index.
   - `finally: shutil.rmtree(tmp_dir)` — **luôn xóa temp**, kể cả khi copyto/parse/upsert lỗi.
7. `process_document_file()` (không đổi): so `content_hash` → nếu trùng thì
   `skipped_duplicate`; nếu không, chunk → embed theo micro-batch `EMBED_BATCH_SIZE` → sparse
   BM25 → `qdrant.upsert()` (xóa vector cũ trước nếu là update).
8. Kết quả map sang nhãn counter (`processed`/`updated`/`skipped`/`failed`) →
   `job_store.increment_and_maybe_finalize()` — `HINCRBY` atomic, tự finalize job khi tổng đã
   xử lý == `docs_total` (an toàn dù nhiều file finalize gần như đồng thời, nhờ Lua state
   machine chỉ cho phép 1 lần `running → final`).
9. **Commit theo batch**: chỉ `consumer.commit()` khi *toàn bộ* task trong batch trả `True`
   (đã xử lý xong hoặc đã đẩy DLQ có chủ đích). Nếu có lỗi ngoài dự kiến (vd Kafka/DLQ hỏng)
   → không commit → Kafka redeliver cả batch ở lần poll sau (idempotency ở bước 7 lo phần đã
   xong).

---

## 7. Song song trong 1 worker (Option C)

- `IngestWorker.sem = asyncio.Semaphore(settings.ingest_max_concurrency)` — tạo trong
  `start()` để bám đúng event loop đang chạy.
- `INGEST_MAX_CONCURRENCY` (mặc định 4) nên **khớp `OLLAMA_NUM_PARALLEL`** (biến môi trường
  của service `ollama` trong compose) — vừa đủ số request embedding chạy song song trên GPU,
  không thừa (tranh chấp VRAM) không thiếu (GPU idle).
- **Vì sao commit-theo-batch chứ không commit-per-message:** với xử lý song song, các file có
  thể hoàn tất **lệch thứ tự** (file nhỏ xong trước file lớn dù vào sau). Nếu commit ngay khi
  1 message xong, có thể vô tình commit offset của message **sau** trong khi message **trước**
  còn đang xử lý dở → nếu worker chết ngay lúc đó, message trước bị mất (không redeliver được
  vì offset đã nhảy qua). Gom cả batch, chỉ commit khi **tất cả** xong, giữ đúng bán chất
  at-least-once.
- Đĩa đỉnh (`GDRIVE_TEMP_DIR`) ≈ `INGEST_MAX_CONCURRENCY × kích thước file lớn nhất đang xử
  lý` — không phụ thuộc tổng dung lượng corpus trên Drive.

---

## 8. Độ bền & phục hồi sự cố

### (A) Kiểm soát tiến trình per-file
- Temp file **chỉ bị xóa trong khối `finally`** của `_handle_remote()` — tức là **sau khi**
  toàn bộ chunk→embed→upsert hoàn tất (hoặc raise lỗi để đi DLQ), không bao giờ xóa sớm.
- `job_store` cộng dồn 4 counter riêng (`docs_processed/failed/skipped/updated`) theo từng
  file — `GET /jobs/{id}` cho biết chính xác đã xong bao nhiêu/N.

### (B) Phục hồi khi crash (Qdrant chết / Ollama sập / mất điện)
| Cơ chế | Vai trò |
| --- | --- |
| Kafka `enable_auto_commit=False` + commit-theo-batch | Message chưa xử lý xong không mất offset → Kafka redeliver khi worker restart |
| Emit-then-mark ở detector | Nếu scheduler crash giữa emit và mark Redis → vòng poll sau tự phát lại |
| `_sweep_temp_dir()` lúc `start()` | Dọn sạch mọi temp mồ côi từ lần crash trước, đảm bảo đĩa sạch mỗi lần worker khởi động |
| **3 tầng idempotency** (xem dưới) | Redelivery/re-emit không tạo dữ liệu trùng |

**3 tầng idempotency:**
```
rclone checksum (md5, tầng mạng)     → không tải lại file không đổi trên Drive
content_hash (sha256, tầng xử lý)    → không re-embed file có nội dung trùng (find_by_source)
point_id = uuid5(source:chunk_index) → upsert Qdrant đè lên chính nó, không tạo vector trùng
```

**Bảng kịch bản drill:**

| Kịch bản | Hành vi hệ thống |
| --- | --- |
| Qdrant chết giữa upsert | `_process_one` raise → `_process_with_retry` retry `INGEST_MAX_RETRIES` lần (backoff `2^n`, tối đa 10s) → nếu vẫn lỗi, batch không commit → Kafka giữ offset → redeliver khi Qdrant sống lại |
| Ollama sập | Tương tự trên (lỗi hạ tầng → retry → redeliver) |
| Mất điện giữa chừng | Worker restart: `_sweep_temp_dir` dọn temp cũ; offset Kafka chưa commit → redeliver; `content_hash`/`point_id` đảm bảo không nhân đôi |
| File corrupt (`ParserError`/`OSError`/`UnicodeDecodeError`) | KHÔNG retry (`_NON_RETRYABLE`) → đẩy thẳng `document-file-dlq` kèm lý do → **vẫn commit** để giải phóng partition, không chặn file khác |
| Kafka/DLQ tự nó lỗi | `_process_one` trả `False` → batch không commit → toàn bộ batch redeliver ở lần poll sau |

---

## 9. Phát hiện thay đổi trên Drive (chi tiết)

- **Không dùng Changes API** (khác với kế hoạch ban đầu) — dùng `rclone lsjson -R --hash`,
  đơn giản hơn, không cần OAuth quyền rộng, tận dụng luôn Service Account read-only sẵn có.
- `--hash` khiến rclone điền `Hashes.md5` từ **metadata Drive trả sẵn** (`md5Checksum`) —
  **không tải nội dung file**, vẫn rẻ như liệt kê thường.
- `change_key = md5 or f"{ModTime}|{Size}"` — ưu tiên md5 (phát hiện đúng cả khi sửa nội dung
  giữ nguyên kích thước); fallback `modtime|size` chỉ dùng cho Google-native docs (Docs/Sheets)
  vốn không có md5 khi export.
- State lưu ở Redis hash `gdrive:seen` (`rel_path → change_key`), **không có TTL** — persist
  qua restart nhờ volume `redis_data`. Lần chạy đầu tiên = full backfill (mọi file coi là
  "changed"); các lần sau chỉ phát phần thực sự đổi.
- **Ghi chú migration một lần:** nếu từng chạy với version cũ (so bằng size), lần poll đầu sau
  khi có md5 sẽ thấy toàn bộ key đổi → phát lại 1 loạt CREATED, nhưng `content_hash` ở tầng
  `process_document_file` sẽ khớp vector đã có → `skipped_duplicate`, không re-embed thật.

---

## 10. Cấu hình (biến môi trường mới)

| Biến | Mặc định | Ý nghĩa |
| --- | --- | --- |
| `INGEST_MAX_CONCURRENCY` | `4` | Số file xử lý song song / worker; cũng là `max_records` mỗi `getmany`. Nên khớp `OLLAMA_NUM_PARALLEL`. |
| `GDRIVE_STREAM_MODE` | `false` | `true` = ephemeral (không mirror); `false` = giữ hành vi `rclone sync` mirror cũ. |
| `GDRIVE_TEMP_DIR` | `/app/data/tmp_ingest` | Thư mục tải-tạm; quét dọn lúc worker khởi động. |
| `GDRIVE_SYNC_INTERVAL_SECONDS` | `0` (tắt, dùng phút) | Chu kỳ poll giây, ưu tiên hơn `GDRIVE_SYNC_INTERVAL_MINUTES` nếu > 0. |
| `KAFKA_TOPIC_FILE_EVENTS` | `document-file-events` | Topic chính, 1 message = 1 file. |
| `KAFKA_TOPIC_FILE_DLQ` | `document-file-dlq` | Topic file lỗi sau khi hết retry / non-retryable. |
| `INGEST_CONSUMER_GROUP` | `file-ingest-group` | Consumer group của `IngestWorker`. |
| `INGEST_MAX_RETRIES` | `3` | Số lần retry tại chỗ cho lỗi hạ tầng trước khi đẩy DLQ. |
| `EMBED_BATCH_SIZE` | `64` | Số chunk gom mỗi lần gọi Ollama `/api/embed`. |
| `WATCH_DEBOUNCE_SECONDS` | `2.0` | Gom event ghi-dở của cùng 1 file (FileWatcher) trước khi phát. |

*(Các biến Drive cũ `GDRIVE_ENABLED`, `GDRIVE_FOLDER_ID`, `GDRIVE_SYNC_INTERVAL_MINUTES` giữ
nguyên ý nghĩa.)*

---

## 11. Docker Compose

**Services hiện tại:** `qdrant`, `ollama`, `redis`, `kafka`, `ingest-worker`, `file-watcher`,
`scheduler`, `api`. Không còn `flower`, không còn service Celery worker/beat.

- **Ollama** bật GPU: `deploy.resources.reservations.devices: [{driver: nvidia, count: all,
  capabilities: [gpu]}]` + `OLLAMA_NUM_PARALLEL: 4` — nền tảng cho song song thật ở mục 7.
- **ingest-worker** (bug đã vá): cần mount `config/rclone.conf` + file key Service Account
  (đường dẫn, không phải nội dung — xem lưu ý bảo mật cuối tài liệu) + network `frontend` để
  tự chạy `rclone copyto` gọi Internet ra Drive. Thiếu 1 trong 2 → `copyto` fail âm thầm,
  vector không tăng dù detector vẫn thấy thay đổi.
- **3-network model:**
  - `frontend` (bridge, có Internet) — service nào cần gọi ra ngoài (Ollama tải model,
    rclone gọi Drive) đứng ở đây.
  - `backend` (bridge, `internal: true`) — cô lập Qdrant/Ollama khỏi Internet, chỉ nội bộ.
  - `ragnet` (bridge) — kênh nói chuyện Redis/Kafka giữa các service.
- Cả `scheduler` lẫn `ingest-worker` mount `./src/app:/app/app` (live code) — sửa code cần
  `docker compose up -d --force-recreate <service>` để nạp lại (không tự hot-reload).

---

## 12. Giám sát & vận hành (thay cho Flower)

Flower đã bị gỡ (chỉ giám sát được Celery task states, không giám sát được worker Kafka).
Thay bằng:

| Nhu cầu | Cách xem |
| --- | --- |
| Trạng thái/tiến trình 1 job | `GET /jobs/{job_id}` — `status, docs_total, docs_processed, docs_failed, docs_skipped, docs_updated, duration_seconds` |
| Danh sách job (phân trang, filter) | `GET /jobs?status=running&limit=20&offset=0` |
| Log realtime của worker | `docker logs -f fpt-ingest-worker` / `fpt-scheduler` / `fpt-file-watcher` |
| Tổng số vector hiện có | `GET /metrics/basic` → field `vectors_count` (đếm qua `QdrantClient.count_points()`) |
| File lỗi sau khi hết retry | Kafka topic `document-file-dlq` (đọc bằng `kafka-console-consumer` hoặc `POST /ingest/event` để replay thủ công) |
| Thử lại 1 job đã fail | `POST /jobs/{job_id}/retry` (chỉ nhận job có `status=failed`) |
| Nạp tức thì không chờ poll | `POST /ingest/run` (toàn `INGEST_FOLDER`) hoặc `POST /ingest/gdrive` (đồng bộ Drive ngay) |

> Chưa có sẵn UI đo **consumer-group lag** (số message tồn trong `document-file-events`) —
> hiện tại chỉ xem qua CLI `kafka-consumer-groups.sh --describe --group file-ingest-group`.
> Nếu cần một dashboard đồ họa kiểu Flower cho kiến trúc Kafka, có thể cân nhắc thêm
> `provectuslabs/kafka-ui` hoặc Redpanda Console vào compose (chưa hiện thực, chỉ là gợi ý).

---

## 13. Ma trận khóa/namespace

| Khóa | Định dạng | Dùng ở đâu |
| --- | --- | --- |
| `doc_id` | `uuid5(NAMESPACE_URL, "doc:" + source)` | Kafka message key (giữ thứ tự per-file cùng partition); namespace temp dir |
| `source_path` | `gdrive/<rel_path>` (Drive) hoặc path tương đối trong `data/inbox` | Khóa logic ổn định trong Qdrant payload (`source_file`) — dùng cho `find_by_source`/`delete_by_source` qua mọi lần re-index |
| `remote_ref` | `gdrive:<rel_path>` | Chỉ có ở stream mode; worker dùng làm nguồn cho `rclone copyto` |
| `point_id` | `uuid5(NAMESPACE_URL, f"{source}:{chunk_index}")` | ID điểm vector trong Qdrant — deterministic, đảm bảo upsert idempotent |

---

## 14. Đánh đổi & giới hạn đã biết

- **Chỉ Google Drive** ở nguồn ephemeral hiện tại — S3/SharePoint/Supabase đã bàn tới nhưng
  **cố ý hoãn** ("hiện thực plan trước, chưa cần đến đây đâu"); kiến trúc event-driven hiện có
  (schema `FileIngestEvent` + `POST /ingest/event`) đã đủ tổng quát để thêm connector khác sau
  mà không đổi phần lõi worker.
- **Polling 20s, không phải push webhook** — đơn giản hơn, không cần endpoint HTTPS public,
  đủ cho demo/vận hành hiện tại; đổi lại độ trễ tối đa ~1 chu kỳ poll thay vì tức thời tuyệt
  đối.
- **Service Account chỉ `drive.readonly`** — không upload được lên Drive qua chính pipeline
  (đúng thiết kế: pipeline chỉ nên đọc). Test cần thêm file phải thao tác thủ công qua tài
  khoản Google Drive thật, không thể tự động qua rclone của pipeline.
- **`gdrive:seen` không có TTL** — persist vĩnh viễn trong Redis `redis_data` volume; xóa thủ
  công (`DEL gdrive:seen`) nếu muốn ép full-rescan.

---

## 15. Ghi chú

- Tài liệu này là **AS-BUILT** (đúng code hiện tại). [streaming_pipeline_plan.md](streaming_pipeline_plan.md)
  là bản **kế hoạch ban đầu** (chọn Google Drive Changes API + `drive_streamer.py`/
  `file_consumer.py`) — khi hiện thực, đội đã chuyển sang phương án `rclone lsjson`-diff đơn
  giản hơn và không cần OAuth phạm vi rộng. Giữ file kế hoạch cũ lại để tham khảo lịch sử
  quyết định, nhưng **về mặt kiến trúc hiện tại hãy coi tài liệu này là nguồn đúng**.
- Bảo mật: file key Service Account (`capable-pixel-...json`) và `config/rclone.conf` chỉ
  được **tham chiếu bằng đường dẫn** trong toàn bộ tài liệu này — không bao giờ chép nội dung
  secret vào đây hay bất kỳ tài liệu nào khác.
