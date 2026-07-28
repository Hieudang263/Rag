# Kiến Trúc Event-Driven Ingestion Pipeline (Stream-Native, Async & Self-Healing)

Tài liệu này mô tả chi tiết kiến trúc nạp dữ liệu bất đồng bộ hướng sự kiện (**Event-Driven Streaming Ingestion Pipeline**) theo hiện trạng triển khai thực tế (**As-Built Architecture**) với 2 luồng nạp dữ liệu chính: **File Upload Trực Tiếp (Manual Upload)** và **Đồng Bộ Google Drive (GDrive Sync)**.

---

## 1. Tổng Quan Kiến Trúc & Sơ Đồ Mermaid

Hệ thống xử lý 2 luồng nạp dữ liệu vào Vector DB (Qdrant) và Cache (Redis) thông qua **Apache Kafka (KRaft mode)**:

1. **Luồng Direct File Upload (Upload Ingestion):** Người dùng gửi file qua API (`POST /ingest/upload`), file được lưu tại `data/inbox/manual/`. `FileWatcher` hoặc API Controller phát `FileIngestEvent` vào Kafka topic `document-file-events`.
2. **Luồng Google Drive Sync (GDrive Ingestion):** `GDriveChangeDetector` trong `fpt-scheduler` định kỳ quét metadata (`rclone lsjson`), băm MD5 và so sánh để phát hiện file mới/sửa/xóa. Các sự kiện được phát vào Kafka topic `document-file-events`. `IngestWorker` dùng `rclone copyto` để tải tạm từng file, bóc tách văn bản, tính toán embedding và xóa ngay file tạm.

```mermaid
flowchart TD
    subgraph Ingestion_Sources["1. Các Nguồn Nạp Dữ Liệu (Ingestion Sources)"]
        S1["Direct File Upload<br/>(fpt-api: POST /ingest/upload → data/inbox/manual/)"]
        S2["Google Drive Storage<br/>(fpt-scheduler: GDriveChangeDetector — rclone lsjson diff)"]
    end

    subgraph Producers_And_Bridge["2. Tầng Phát Hiện & Phát Sự Kiện (Producers & Connectors)"]
        P1["Local File Watcher / API Ingress<br/>(fpt-file-watcher / fpt-api)"]
        P2["GDrive Change Publisher<br/>(Phát sự kiện thêm/sửa/xóa file GDrive)"]
    end

    subgraph Kafka_Event_Bus["3. Tầng Hàng Đợi Sự Kiện (Apache Kafka — KRaft Mode)"]
        K1["Topic: 'document-file-events'<br/>(Events từ File Upload & Google Drive)"]
        K3["Topic DLQ: 'document-file-dlq'<br/>(Dead Letter Queue chứa lỗi không thể phục hồi)"]
    end

    subgraph State_And_Cache["4. Tầng Điều Phối & Cache (Redis State Store)"]
        R1[("Redis Job & Task Store<br/>job:xxxx, job_files:xxxx")]
        R2[("Redis Concurrency & Reconciliation Locks<br/>gdrive:seen, gdrive:in_flight:xxxx")]
        R3[("Redis Category Cache<br/>b2c:categories")]
    end

    subgraph Worker_Layer["5. Tầng Thực Thi Nạp Dữ Liệu Song Song (IngestWorker Process)"]
        W1["Kafka Consumer Batch Puller<br/>(aiokafka — Batch multi-topic subscription)"]
        W2["Asyncio Semaphore Guard (N=4)<br/>(Xử lý 4 task song song)"]
        W3["Ephemeral File Downloader & Cleaner<br/>(Tải tạm 1 file qua rclone -> Parse -> Xóa file đĩa)"]
        W4["CDC Row Transformer<br/>(Format text row -> Deterministic UUIDv5 Point ID)"]
    end

    subgraph AI_Vector_Store["6. Tầng AI & Vector Database"]
        E1["Ollama Embedding Engine<br/>(nomic-embed-text — GPU Accelerated, OLLAMA_NUM_PARALLEL=4)"]
        E2[("Qdrant Vector Database<br/>Collection: 'documents' — HNSW Cosine Indexing")]
    end

    %% Luồng 1: Upload
    S1 --> P1
    P1 -- "Emit FileIngestEvent (path: manual/...)" --> K1

    %% Luồng 2: GDrive
    S2 --> P2
    P2 -- "Emit FileIngestEvent (path: gdrive/...)" --> K1

    %% Processing
    K1 --> W1
    W1 --> W2

    %% Processing File Events (Upload / GDrive)
    W2 -- "File Event" --> W3
    W3 -- "Text Chunks" --> E1

    E1 -- "Vectors 768d" --> E2

    %% State & Commitment
    W2 -- "Release in_flight lock & Job Status" --> R1
    W2 -- "Update seen_key MD5" --> R2
    W1 -- "Commit Kafka Offset (Batch Safe)" --> K1
    W1 -- "Commit Kafka Offset (Batch Safe)" --> K2
    W2 -. "Permanent / Malformed Error" .-> K3
```

---

## 2. Chi Tiết 3 Luồng Nạp Dữ Liệu (Detailed Ingestion Flows)

### 2.1 Luồng 1: Direct File Upload (Upload Ingestion)
- **Đường đi dữ liệu:** Người dùng gọi API `POST /ingest/upload` $\rightarrow$ File được ghi trực tiếp vào đĩa đích `data/inbox/manual/` $\rightarrow$ `fpt-file-watcher` (Watchdog real-time) hoặc API Controller phát sự kiện `FileIngestEvent` vào Kafka topic `document-file-events` với prefix đường dẫn `manual/`.
- **Đặc điểm xử lý:** File có sẵn trên đĩa cục bộ, `IngestWorker` trực tiếp đọc file từ `/app/data/inbox/manual/`, bóc tách nội dung (PDF, DOCX, PPTX, TXT), chia nhỏ văn bản thành các chunk (Text Chunks), tính toán vector embedding thông qua Ollama GPU và upsert vào Qdrant.

### 2.2 Luồng 2: Google Drive Sync (GDrive Ingestion)
- **Đường đi dữ liệu:** `fpt-scheduler` chạy `GDriveChangeDetector` theo chu kỳ 20 giây $\rightarrow$ Gọi lệnh `rclone lsjson` lấy metadata và mã hash MD5 của toàn bộ cây thư mục Google Drive $\rightarrow$ So sánh diff với trạng thái đã lưu trong Redis (`gdrive:seen`) và Qdrant DB.
- **Phát sự kiện & Nạp Ephemeral:**
  - Phát sự kiện `CREATED`, `MODIFIED` hoặc `REMOVED` vào topic `document-file-events`.
  - `IngestWorker` nhận sự kiện sẽ dùng `rclone copyto` tải đúng **1 file đó** về thư mục tạm cục bộ (`/tmp/gdrive_temp/`), bóc tách văn bản, tính toán embedding và **xóa ngay file tạm khỏi đĩa** sau khi hoàn thành.
  - **Quản lý khóa:** Hệ thống sử dụng khóa Redis `gdrive:in_flight:{rel_path}` (TTL 1 giờ) để chống trùng lặp job khi quét nhiều chu kỳ.

---

## 3. Nguyên Lý Kỹ Thuật & Thiết Kế Kiến Trúc (Core Engineering Principles)

### 3.1 Ephemeral Stream-Native Ingestion (Kiến Trúc Không Mirror Đĩa)
- **Nguyên lý:** Hệ thống không thực hiện mirror toàn bộ dung lượng Google Drive hay sao chép toàn bộ cơ sở dữ liệu về đĩa cục bộ. Chỉ duy nhất dữ liệu metadata (tên file, hash MD5, thông điệp CDC) được trung chuyển qua Kafka Stream.
- **Tải tạm theo nhu cầu (On-Demand Ephemeral Fetch):** File chỉ được tải về đĩa tạm đúng 1 file duy nhất tại thời điểm tiêu thụ của `IngestWorker` và bị xóa lập tức trong khối `finally`.
- **Giới hạn bộ nhớ đỉnh (Peak Storage Boundary):** Dung lượng ổ đĩa tối đa tiêu thụ tại bất kỳ thời điểm nào luôn được khống chế ở mức $\text{Dung lượng đĩa} \approx \text{Concurrency} \times \text{Size}_{\text{max\_file}}$, bảo vệ hệ thống khỏi nguy cơ tràn đĩa.

### 3.2 Xử Lý Bất Đồng Bộ Song Song & Gia Tốc GPU (Asyncio Concurrency & GPU Acceleration)
- **Asyncio Semaphore (N=4):** `IngestWorker` tiêu thụ dữ liệu theo lô từ Kafka (`consumer.getmany(max_records=4)`), điều phối thực thi đồng thời 4 task bất đồng bộ qua `asyncio.Semaphore(ingest_max_concurrency=4)`.
- **Gia Tốc VRAM GPU Ollama:** Service `fpt-ollama` được cấu hình xử lý song song (`OLLAMA_NUM_PARALLEL=4`) kết hợp GPU passthrough. Khi 4 luồng worker đồng thời gửi request tạo vector embedding (`nomic-embed-text`), GPU VRAM thực thi tính toán ma trận song song, tối ưu hóa băng thông nạp dữ liệu.

### 3.3 Đảm Bảo Cam Kết At-Least-Once & Xử Lý Lỗi DLQ (Dead Letter Queue)
- **Cam kết theo Lô Thủ Công (Manual Commit-by-Batch):** Worker tắt chế độ auto-commit của Kafka (`enable_auto_commit=False`). Offset chỉ được commit khi toàn bộ message trong lô đã được nạp an toàn vào Qdrant/Redis hoặc đã chuyển sang DLQ.
- **Dead Letter Queue (DLQ):** Nếu tệp tin bị hỏng định dạng vĩnh viễn (lỗi PDF corrupt, không thể parse sau số lần retry tối đa), sự kiện được gửi sang topic `document-file-dlq`. Message gốc được commit để giải phóng Kafka partition, ngăn chặn hiện tượng nghẽn luồng xử lý (Infinite Retry Loop).

### 3.4 Cơ Chế Tự Phục Hồi & Tự Đồng Bộ (Self-Healing Reconciliation)
Hệ thống duy trì tính nhất quán tuyệt đối giữa Google Drive và Qdrant Vector DB thông qua cơ chế Reconciliation kép được bảo vệ bằng khoá Redis:

```text
Google Drive / DB Metadata ──┐
                             ├──► [Đối chiếu & Kiểm tra điều kiện] ──► Phát Kafka Event
Qdrant Vector DB Point IDs   ┘         │
                                       ├── 1. Khớp hash nhưng thiếu Vector trong Qdrant?
                                       │      └─► CHỈ nạp lại khi KHÔNG có Job chạy (not has_running)
                                       ├── 2. File đang được Worker xử lý?
                                       │      └─► Bỏ qua nhờ cờ gdrive:in_flight:{rel_path}
                                       └── 3. File bị xóa ở Nguồn nhưng còn Vector trong Qdrant?
                                              └─► CHỈ xóa Vector mồ côi khi KHÔNG in_flight
```

1. **Khóa chống lặp `in_flight`:** Ngay khi phát sự kiện cho một file, scheduler đặt khóa Redis `gdrive:in_flight:{rel_path}` (TTL 1 giờ). Nếu file lớn đang được xử lý, các chu kỳ quét tiếp theo sẽ tự động bỏ qua file này.
2. **Kiểm tra trạng thái Job đang chạy (`not has_running`):** Tránh nạp trùng lặp khi hệ thống đang xử lý một Job đồng bộ sẵn có.
3. **Dọn dẹp Vector mồ côi an toàn (Safe Orphan Purging):** Khi file bị xóa trên Google Drive hoặc bản ghi bị gỡ ở database, hệ thống phát sự kiện `REMOVED` / `op='d'` để xóa vector tương ứng trên Qdrant một cách chính xác.

---

## 4. Chi Tiết Các Component Worker

### 4.1 `fpt-scheduler`
- **Quét metadata định kỳ (Mỗi 20 giây):** Thực thi lệnh `rclone lsjson` lấy bảng băm MD5 từ Google Drive, so sánh khác biệt với Redis (`gdrive:seen`) và Qdrant DB.
- **Phát sự kiện có kiểm soát:** Tạo `job_id` phát sự kiện vào Kafka `document-file-events` và cập nhật trạng thái trong Redis Job Store.
- **RAG Evaluation Loop:** Kích hoạt chu kỳ chấm điểm RAG Triad tự động khi được cấu hình.

### 4.2 `fpt-ingest-worker`
- **Single-Topic Consumer:** Đăng ký tiêu thụ tin nhắn từ `document-file-events`.
- **Tự động khởi tạo Qdrant Collection:** Tự động kiểm tra/tạo mới collection `documents` (vector size 768, HNSW Cosine Indexing).
- **Phân luồng xử lý:** Tự động điều hướng xử lý file (nạp tạm, bóc tách text chunking, tạo embedding và upsert vào Qdrant).

### 4.4 `fpt-file-watcher`
- Giám sát thời gian thực thư mục cục bộ `data/inbox/` (phân biệt subfolder `manual/`).
- Phát sự kiện `CREATED`, `MODIFIED`, `REMOVED` vào Kafka ngay khi có file được thêm mới hoặc chỉnh sửa.

---

## 5. Bảo Đảm Tính Toàn Vẹn & Khả Năng Phục Hồi (Reliability & Fault Tolerance)

| Kịch Bản Sự Cố | Cơ Chế Bảo Vệ / Phục Hồi | Hành Vi Hệ Thống |
| :--- | :--- | :--- |
| **Worker Crash khi đang nạp** | Kafka Manual Commit (`enable_auto_commit=False`) + TTL `in_flight` | Message chưa commit tự động được Kafka giao lại cho Worker mới. Khóa `in_flight` tự hết hạn. |
| **File PDF Corrupt / Parser Error** | Exponential Retry (3 lần) + DLQ Topic `document-file-dlq` | Thử lại 3 lần thất bại, Worker ghi log, đánh dấu file `"failed"`, đẩy sang DLQ và commit offset để chạy tiếp. |
| **Khởi động lại toàn bộ Stack** | `Qdrant.ensure_collection` + Reconciliation Loop | Collection Qdrant tự động khởi tạo chuẩn, hệ thống tự động kiểm tra và đồng bộ lại dữ liệu thiếu mà không cần thao tác thủ công. |
