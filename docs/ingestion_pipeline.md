# Kiến Trúc Event-Driven Multi-Source Ingestion Pipeline (5 Nguồn Nạp, Stream-Native, Async & Self-Healing)

Tài liệu này mô tả chi tiết kiến trúc nạp dữ liệu bất đồng bộ hướng sự kiện (**Event-Driven Streaming Ingestion Pipeline**) theo hiện trạng triển khai thực tế (**As-Built Architecture**) cho toàn bộ **5 nguồn nạp dữ liệu** của hệ thống: **Local File Upload**, **Google Drive Storage**, **Telegram Bot**, **Email Inbox (IMAP IDLE)**, và **AWS S3 / LocalStack**.

Hệ thống kết hợp cơ chế phát hiện sự kiện thời gian thực (**Real-Time Webhook / IMAP IDLE / SQS / Linux Inotify**), xử lý song song bất đồng bộ (`asyncio.Semaphore`), nhận diện và chuẩn hóa tiêu đề động (`HeadingService`), khử trùng lặp xuyên nguồn (`Cross-Source Alias Deduplication`), tạo biểu diễn vector lai (**Dense 768d + Sparse BM25** cho Hybrid Search), và cơ chế tự động đối chiếu/phục hồi (**Reconciliation Loop**).

---

## 1. Tổng Quan Kiến Trúc & Sơ Đồ Mermaid

Hệ thống điều phối luồng dữ liệu từ 5 nguồn độc lập vào **Qdrant Vector DB** và **Redis State Store** thông qua hàng đợi sự kiện trung tâm **Apache Kafka (KRaft mode)**:

```mermaid
flowchart TD
    subgraph Ingestion_Sources["1. Các Nguồn Nạp Dữ Liệu (5 Multi-Source Ingestion)"]
        S1["1. Local Upload<br/>(POST /ingest/upload → data/inbox/manual/)"]
        S2["2. Google Drive<br/>(Drive API Webhook / rclone lsjson diff)"]
        S3["3. Telegram Bot<br/>(Bot API Webhook/Polling → data/telegram/)"]
        S4["4. Email Inbox<br/>(IMAP IDLE Socket → data/email/)"]
        S5["5. AWS S3 / LocalStack<br/>(S3 Event Notification → SQS -> data/s3/)"]
    end

    subgraph Producers_And_Bridge["2. Tầng Phát Hiện & Phát Sự Kiện (Watchers & Webhooks)"]
        P1["fpt-file-watcher<br/>(Linux Inotify Watchdog)"]
        P2["GDriveWatchService / Webhook Receiver<br/>(fpt-webhook-receiver + cloudflared)"]
        P3["TelegramWatchService<br/>(trong fpt-scheduler)"]
        P4["EmailWatchService<br/>(trong fpt-scheduler)"]
        P5["S3WatchService<br/>(trong fpt-scheduler)"]
    end

    subgraph Kafka_Event_Bus["3. Tầng Hàng Đợi Sự Kiện (Apache Kafka — KRaft Mode)"]
        K1["Topic: 'document-file-events'<br/>(prefix: manual/, gdrive/, telegram/, email/, s3/)"]
        K3["Topic DLQ: 'document-file-dlq'<br/>(Dead Letter Queue cho file lỗi không thể phục hồi)"]
    end

    subgraph State_And_Cache["4. Tầng Điều Phối & Cache (Redis State Store)"]
        R1[("Redis Job & Task Store<br/>job:xxxx, job_files:xxxx")]
        R2[("Redis Dedup & In-Flight Locks<br/>gdrive:seen, gdrive:in_flight, email:seen...")]
    end

    subgraph Worker_Layer["5. Tầng Thực Thi Nạp Dữ Liệu Song Song (fpt-ingest-worker)"]
        W1["Kafka Consumer Batch Puller<br/>(aiokafka — enable_auto_commit=False)"]
        W2["Asyncio Semaphore Guard (N=4)<br/>(Xử lý đồng thời 4 file song song)"]
        W3["Cross-Source Alias Deduplication<br/>(Kiểm tra hash trùng lặp / tạo source alias)"]
        W4["Parser & Dynamic Heading Normalization<br/>(OCR vie+eng + HeadingService JSON Rules)"]
        W5["Multi-Strategy Chunker<br/>(Gắn metadata section_title từ # Heading)"]
    end

    subgraph AI_Vector_Store["6. Tầng AI & Hybrid Vector Database"]
        E1["Ollama Dense Embedder<br/>(nomic-embed-text 768d micro-batch)"]
        E2["Sparse BM25 Encoder<br/>(Thuần Python IDF BM25 cho Hybrid Search RRF)"]
        Q1[("Qdrant Vector Database<br/>Collection: 'documents' — HNSW Cosine + Sparse Index")]
    end

    %% Luồng phát sự kiện
    S1 --> P1
    S2 --> P2
    S3 --> P3
    S4 --> P4
    S5 --> P5

    P1 -- "manual/..." --> K1
    P2 -- "gdrive/..." --> K1
    P3 -- "telegram/..." --> K1
    P4 -- "email/..." --> K1
    P5 -- "s3/..." --> K1

    %% Processing
    K1 --> W1
    W1 --> W2
    W2 --> W3
    W3 -- "File mới / Cập nhật" --> W4
    W3 -. "Trùng content_hash (khác nguồn)" .-> Q1
    W4 --> W5
    W5 --> E1 & E2
    E1 & E2 --> Q1

    %% State & Commit
    W2 -- "Cập nhật trạng thái Job & lock" --> R1 & R2
    W1 -- "Commit Offset Thủ Công (Batch Safe)" --> K1
    W2 -. "Lỗi vĩnh viễn / Corrupt" .-> K3
```

---

## 2. Chi Tiết 5 Luồng Nạp Dữ Liệu (Detailed Ingestion Flows)

Hệ thống lưu trữ vật lý được thiết kế theo kiến trúc **Clean Architecture** với 5 thư mục con song song trong `data/` (`data/inbox/`, `data/gdrive/`, `data/telegram/`, `data/email/`, `data/s3/`), bảo đảm không chồng lấp hay xung đột sự kiện giám sát.

### 2.1 Luồng 1: Direct File Upload (Manual Upload)
- **Đường đi dữ liệu:** Người dùng hoặc ứng dụng gọi API `POST /ingest/upload` $\rightarrow$ Tệp tin được ghi trực tiếp vào `data/inbox/manual/` $\rightarrow$ Service `fpt-file-watcher` (giám sát Inotify thời gian thực) phát hiện sự kiện tạo mới/chỉnh sửa và phát `FileIngestEvent` với prefix `manual/` vào topic `document-file-events`.
- **Đặc điểm xử lý:** Tệp tin nằm trên đĩa cục bộ, Worker xử lý tức thì với hỗ trợ đa định dạng (`.pdf`, `.docx`, `.pptx`, `.txt`, `.md`).

### 2.2 Luồng 2: Google Drive Ingestion (Drive Sync & Real-Time Webhook)
- **Đường đi dữ liệu (2 cơ chế hoạt động song song):**
  - **Real-Time Push Notification (Chính):** Service `fpt-webhook-receiver` (`/webhooks/gdrive`) thông qua Cloudflare Tunnel nhận thông điệp Push từ Google ngay khi có sự kiện tạo/sửa/xóa tệp tin trên Drive $\rightarrow$ Phát sự kiện `gdrive/...` vào Kafka chỉ sau vài giây.
  - **Reconciliation Polling (Lưới an toàn):** `GDriveWatchService` (trong `fpt-scheduler`) định kỳ chạy lệnh `rclone lsjson` lấy bảng băm MD5 toàn bộ thư mục, đối chiếu diff với Redis (`gdrive:seen`) và Qdrant DB để phát bù các sự kiện bị lỡ.
- **Khóa chống lặp & Stream Mode:**
  - Ngay khi phát sự kiện, hệ thống đặt khóa Redis `gdrive:in_flight:{rel_path}` (TTL 1 giờ) để ngăn các chu kỳ quét tiếp theo phát lặp lại file đang xử lý.
  - Hỗ trợ `GDRIVE_STREAM_MODE=true`: Chỉ tải tạm từng file về đĩa ephemeral (`data/tmp_ingest/`), bóc tách, nhúng vector và **xóa ngay file tạm sau khi hoàn tất**, không mirror toàn bộ dung lượng Drive về máy chủ.

### 2.3 Luồng 3: Email Ingestion (Gmail / Yahoo IMAP IDLE)
- **Đường đi dữ liệu:** `EmailWatchService` (trong `fpt-scheduler`) duy trì kết nối **IMAP IDLE TCP Socket** (hoặc Polling dự phòng) tới máy chủ thư điện tử.
- Khi có email mới chứa tệp tin đính kèm hợp lệ, dịch vụ tự động tải file vào `data/email/<uid>/<filename>`, chuẩn hóa tên tệp và phát sự kiện `email/<uid>/...` vào Kafka.
- Khóa Redis `email:seen` ghi nhận UID các thư đã nạp để bảo đảm không xử lý lại khi kết nối lại socket.

### 2.4 Luồng 4: Telegram Bot Ingestion
- **Đường đi dữ liệu:** `TelegramWatchService` (chạy long-polling trong `fpt-scheduler` hoặc Webhook) tiếp nhận tệp tin do người dùng hoặc nhóm chat gửi qua Bot Telegram.
- Tệp tin được lưu tại `data/telegram/<chat_id>/<file_name>`, sự kiện `telegram/<chat_id>/...` được gửi vào Kafka.
- **Tương tác hai chiều:** Sau khi `IngestWorker` xử lý thành công và nạp vào Qdrant, hệ thống chủ động gọi Telegram SendMessage API thông báo kết quả cho người dùng ngay trong ô chat.

### 2.5 Luồng 5: AWS S3 / LocalStack Ingestion (Real-Time SQS Event)
- **Đường đi dữ liệu:** `S3WatchService` lắng nghe hàng đợi SQS (`s3-ingest-queue`). Khi có tệp tin mới trên S3 Bucket (`fpt-document-inbox`), thông điệp S3 Event Notification lập tức được đẩy vào SQS.
- Dịch vụ nhận thông điệp, tải tệp về `data/s3/` (hoặc Stream mode) và phát sự kiện `s3/...` vào Kafka.
- Hỗ trợ hoàn toàn môi trường giả lập **LocalStack** cho kiểm thử local mà không tốn chi phí cloud.

---

## 3. Nguyên Lý Kỹ Thuật & Thiết Kế Kiến Trúc (Core Engineering Principles)

### 3.1 Khử Trùng Lặp Xuyên Nguồn & Bí Danh Nguồn (Cross-Source Alias Deduplication)
Hệ thống tính toán mã băm MD5/SHA256 (`content_hash`) cho mọi tài liệu trước khi bóc tách. Tại tầng `process_document_file`, cơ chế khử trùng kép được kích hoạt:
1. **Trùng cùng nguồn (`source` + `content_hash`):** Tệp tin không có sự thay đổi nội dung $\rightarrow$ Trả về trạng thái `skipped_duplicate`.
2. **Trùng nội dung từ nguồn khác (`content_hash` trùng nhưng khác `source_file`):** Ví dụ một báo cáo được tải qua cả Telegram lẫn Google Drive. Hệ thống **không** chạy lại OCR hay tạo thêm vector trùng lặp trong Qdrant; thay vào đó gọi `qdrant_client.add_source_alias(content_hash, source)` để liên kết tên tệp mới vào bản ghi vector hiện có $\rightarrow$ Trả về trạng thái `skipped_duplicate_content`.

### 3.2 Nhận Diện Tiêu Đề Động & Chuẩn Hóa Cấu Trúc (`HeadingService`)
- Thay vì định nghĩa cứng biểu thức chính quy (regex) trong mã nguồn, hệ thống sử dụng module `HeadingService` đọc cấu hình từ khóa từ file JSON độc lập **`header_keywords.json`**:
  - `glued_prefixes`: Nhận diện và tách tiêu đề bị dính liền với đoạn văn trên cùng 1 dòng (vd: `Chương 1: Tổng quan...`, `Điều 5. Phạm vi...`).
  - `level1_keywords`, `level1_numbered_keywords`, `level1_prefixes`: Danh sách từ khóa cấp 1 (vd: `Bài tập lớn`, `Tài liệu tham khảo`, `Mục lục`, `Kính gửi`, `Quyết định`...).
  - Các cờ tắt/bật: `enable_roman_numerals`, `enable_numbered_headings`, `enable_letter_headings`.
- **Hot-Reload thời gian thực:** `HeadingService` tự động kiểm tra mtime của file `header_keywords.json` (cache bộ nhớ với ngưỡng kiểm tra đĩa 2 giây), cho phép thêm/xóa từ khóa tiêu đề và áp dụng lập tức cho tài liệu mới mà không cần khởi động lại container.
- Các dòng tiêu đề được chuẩn hóa về cú pháp Markdown (`#`, `##`, `###`) và được `Chunker` bóc tách đưa vào metadata `section_title`, giúp mô hình LLM hiểu chính xác bối cảnh phân cấp tài liệu.

### 3.3 Nhúng Vector Lai (Dense 768d + Sparse BM25 Hybrid Indexing)
Mỗi đoạn văn bản sau khi chia nhỏ (Chunking) được mã hóa thành 2 trường vector đồng thời trong cùng một điểm dữ liệu (`QdrantPoint`):
1. **Dense Vector (768 chiều):** Tạo bởi mô hình Ollama `nomic-embed-text` qua cơ chế xử lý lô (`embed_batch`), thu giữ bối cảnh ngữ nghĩa sâu.
2. **Sparse Vector (BM25 IDF):** Tính toán trực tiếp bằng module thuần Python `SparseEncoder` (không qua mạng), lưu trữ tần suất từ khóa chính xác.
- Sự kết hợp này cho phép tầng Tìm kiếm sử dụng thuật toán **Reciprocal Rank Fusion (RRF)**, vừa bắt đúng từ khóa chuyên ngành, vừa hiểu chính xác ngữ nghĩa câu hỏi.

### 3.4 Xử Lý Song Song Bất Đồng Bộ & Giới Hạn Concurrency
- **Asyncio Semaphore (N=4):** `IngestWorker` tiêu thụ tin nhắn từ Kafka theo lô (`consumer.getmany(max_records=4)`), điều phối thực thi song song qua `asyncio.Semaphore(settings.ingest_max_concurrency=4)`.
- **Ollama GPU & VRAM Budgeting:** Service `fpt-ollama` được tinh chỉnh (`OLLAMA_NUM_PARALLEL=1`, `OLLAMA_KEEP_ALIVE=30m`) bảo đảm không bị tràn VRAM khi chạy đồng thời với mô hình LLM trả lời chat, giữ hiệu năng nạp ổn định.

### 3.5 Cam Kết Lô Thủ Công (Manual Batch Commit) & Dead Letter Queue (DLQ)
- **At-Least-Once Commitment:** Chế độ auto-commit của Kafka bị tắt (`enable_auto_commit=False`). Offset chỉ được commit sau khi toàn bộ tệp tin trong lô đã được upsert thành công vào Qdrant và ghi nhận trạng thái vào Redis.
- **Dead Letter Queue (`document-file-dlq`):** Với các tệp tin hỏng định dạng vĩnh viễn (`ParserError`, PDF corrupt), sau khi retry thất bại đủ số lần (`INGEST_MAX_RETRIES=3`), Worker đánh dấu `"failed"`, chuyển sự kiện sang topic DLQ và commit offset gốc để giải phóng partition, ngăn chặn vòng lặp vô tận (Infinite Retry Loop).

---

## 4. Chi Tiết Các Service Trong Stack (`docker-compose.yml`)

| Service Container | Command / Module | Chức Năng Nhiệm Vụ |
| :--- | :--- | :--- |
| **`fpt-kafka`** | Apache Kafka KRaft | Event Bus trung tâm chứa topic `document-file-events` và `document-file-dlq`. |
| **`fpt-redis`** | Redis 7 Alpine | State Store lưu job metadata (`job:xxx`), khóa dedup (`gdrive:seen`, `email:seen`) và khóa chống lặp (`in_flight`). |
| **`fpt-qdrant`** | Qdrant v1.13 | Hybrid Vector Database quản lý collection `documents` (HNSW Cosine + Sparse BM25 Index). |
| **`fpt-ollama`** | Ollama Engine | Cung cấp mô hình embedding `nomic-embed-text` (768d) và LLM `qwen2.5:3b-instruct` / `llama3.2`. |
| **`fpt-ingest-worker`** | `app.workers.ingest_worker` | Kafka Consumer tiêu thụ sự kiện per-file, gọi `process_document_file`, xử lý OCR, Heading normalizer, Chunking, Hybrid Embedding và Upsert Qdrant. |
| **`fpt-file-watcher`** | `app.workers.file_watcher` | Giám sát Inotify thời gian thực trên thư mục `data/inbox/manual/`, phát sự kiện `manual/...` vào Kafka. |
| **`fpt-scheduler`** | `app.workers.scheduler` | Chạy các Watch Service đồng bộ và real-time: `GDriveWatchService`, `EmailWatchService`, `TelegramWatchService`, `S3WatchService`, cùng vòng lặp **Reconciliation** và **RAG Triad Eval**. |
| **`fpt-webhook-receiver`** | `app.workers.webhook_receiver` | Endpoint FastAPI chuyên biệt (`/webhooks/gdrive`) tiếp nhận Push Notification từ Google Drive API theo thời gian thực. |
| **`fpt-cloudflared`** & **`fpt-tunnel-registrar`** | Cloudflare Tunnel | Tự động tạo đường hầm HTTPS public cho Webhook Receiver và đăng ký URL tự động, không cần cấu hình thủ công. |
| **`fpt-localstack`** | LocalStack 3.8 | Giả lập AWS S3 + SQS cho luồng S3 Event Notification cục bộ. |

---

## 5. Bảo Đảm Tính Toàn Vẹn & Khả Năng Phục Hồi (Reliability & Self-Healing)

| Kịch Bản Sự Cố | Cơ Chế Bảo Vệ / Phục Hồi | Hành Vi Hệ Thống |
| :--- | :--- | :--- |
| **Worker Crash khi đang xử lý file** | Kafka Manual Commit (`enable_auto_commit=False`) + TTL `in_flight` (1 giờ) | Offset chưa commit được Kafka redeliver cho Worker khác. Khóa `in_flight` tự hết hạn, dữ liệu upsert idempotent vào Qdrant dựa trên `point_id` deterministic. |
| **Tệp tin hỏng / Lỗi bóc tách (ParserError)** | Exponential Retry + Dead Letter Queue (`document-file-dlq`) | Thử lại 3 lần thất bại, Worker ghi nhận log lỗi, gửi message sang DLQ và commit offset để tiếp tục xử lý các file khác trong lô. |
| **Khởi động lại toàn bộ Stack / Mất đồng bộ** | `Qdrant.ensure_collection` + Reconciliation Loop | Collection Qdrant tự khởi tạo chỉ mục chuẩn; vòng lặp Reconciliation tự động phát hiện file thiếu vector để nạp bù hoặc xóa dọn vector mồ côi (`op='d'`) khi file đã bị xóa ở nguồn. |
| **Cập nhật từ khóa tiêu đề khi hệ thống đang chạy** | `HeadingService` Hot-Reloading (`header_keywords.json`) | Ngay khi chỉnh sửa file `header_keywords.json`, các tệp tài liệu tiếp theo tự động áp dụng từ khóa mới mà không cần khởi động lại `fpt-ingest-worker`. |
