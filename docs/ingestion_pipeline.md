# Kiến Trúc Event-Driven Ingestion Pipeline (Stream-Native, Async & Self-Healing)

Tài liệu này mô tả chi tiết kiến trúc nạp dữ liệu bất đồng bộ hướng sự kiện (**Event-Driven Streaming Ingestion Pipeline**) theo đúng hiện trạng triển khai thực tế (**As-Built Architecture**). Hệ thống đã loại bỏ hoàn toàn mô hình batch Celery/Beat cũ để chuyển sang **Kafka-Native Streaming**, **Ephemeral Storage (Không mirror đĩa)**, **Xử lý song song GPU (GPU Concurrency)** và **Tự phục hồi dữ liệu (Self-Healing Reconciliation)**.

---

## 1. Tổng Quan Kiến Trúc & Sơ Đồ Mermaid

Hệ thống được tổ chức thành các tầng luồng độc lập, giao tiếp hoàn toàn thông qua **Apache Kafka (KRaft mode)** và **Redis**, đảm bảo phân tách trách nhiệm (Decoupled) và khả năng chịu tải cao (High Throughput):

1. **Tầng Phát Hiện Thay Đổi (Producers):** `GDriveChangeDetector` (trong `fpt-scheduler`), `FileWatcher` (chờ sự kiện thư mục local), và `REST API Ingress` (phát sự kiện từ phía người dùng).
2. **Tầng Trung Chuyển Sự Kiện (Event Stream):** Kafka Topic `document-file-events` đóng vai trò là hàng đợi sự kiện bền vững, hỗ trợ Backpressure và Re-delivery.
3. **Tầng Xử Lý & Nạp Vector (Consumers/Workers):** `IngestWorker` tiêu thụ sự kiện từ Kafka theo lô (Batching), nạp tạm tệp tin từ Google Drive (`rclone copyto`), bóc tách văn bản, tạo embedding song song qua **Ollama (GPU Accelerated)** và lưu điểm vector vào **Qdrant Vector DB**.
4. **Tầng Trạng Thái & Quản Lý Job (State Store):** **Redis** lưu trữ cờ khoá (`in_flight`), bộ đếm tiến độ Job (`job:{job_id}`), trạng thái từng tệp (`job_files:{job_id}`) và lịch sử đồng bộ MD5 (`seen_key`).

```mermaid
flowchart TD
    subgraph Event_Producers["1. Tầng Phát Hiện & Phát Sự Kiện (Event Producers)"]
        A1["GDriveChangeDetector\n(fpt-scheduler — Rclone lsjson Metadata Diff)"]
        A2["REST API Ingress\n(fpt-api — POST /ingest/upload, /ingest/run, /jobs)"]
        A3["Local File Watcher\n(fpt-file-watcher — Watchdog real-time)"]
    end

    subgraph Event_Bus["2. Tầng Hàng Đợi Sự Kiện (Kafka Event Bus — KRaft Mode)"]
        B1["Kafka Topic: 'document-file-events'\n(Partitioned, Persistent Log)"]
        B2["Kafka DLQ Topic: 'document-file-dlq'\n(Dead Letter Queue cho lỗi không thể phục hồi)"]
    end

    subgraph State_And_Locking["3. Tầng Điều Phối & Trạng Thái (Redis State Store)"]
        C1[("Redis Job Store\n(job:xxxx, job_files:xxxx)") ]
        C2[("Redis Concurrency & Healing Locks\n(gdrive:seen, gdrive:in_flight:xxxx)")]
    end

    subgraph Worker_Execution_Tier["4. Tầng Thực Thi Nạp Dữ Liệu Song Song (IngestWorker Process)"]
        D1["Kafka Consumer Batch Puller\n(aiokafka — Batch max_records=4)"]
        D2["Asyncio Semaphore Guard (N=4)\n(Xử lý 4 file song song qua asyncio.gather)"]
        D3["Ephemeral Downloader\n(rclone copyto -> Thư mục tạm -> Xóa sau khi xong)"]
        D4["Document Parser & Splitter\n(PDF / DOCX / PPTX -> Text Chunks)"]
    end

    subgraph AI_And_Storage["5. Tầng AI & Lưu Trữ Vector DB"]
        E1["Ollama Embedding Engine\n(nomic-embed-text — GPU Accelerated, OLLAMA_NUM_PARALLEL=4)"]
        E2[("Qdrant Vector Database\n(Collection: 'documents' — HNSW Indexing)")]
    end

    %% Flow từ Producers sang Kafka
    A1 -- "Emit CREATED / MODIFIED / REMOVED\n[đặt cờ in_flight]" --> B1
    A2 -- "Emit User Upload Event" --> B1
    A3 -- "Emit Local File Event" --> B1

    %% Flow Kafka sang Worker
    B1 -- "Poll Batch (1000ms / 4 msgs)" --> D1
    D1 -- "Dispatch Tasks" --> D2
    D2 -- "Tải tạm 1 file" --> D3
    D3 -- "Truyền content" --> D4
    D4 -- "Gửi chunks (Parallel)" --> E1
    E1 -- "Trả vectors 768d (GPU)" --> E2
    D2 -- "Xóa file tạm & gỡ cờ in_flight" --> C2
    D2 -- "Cập nhật Job counters & File status" --> C1
    D1 -- "Commit Kafka Offset (Sau khi cả Batch an toàn)" --> B1
    D2 -. "Lỗi vĩnh viễn / Malformed" .-> B2
```

---

## 2. Lý Thuyết Nền Tảng & Thiết Kế Kỹ Thuật (Core Engineering Theory)

### 2.1 Từ Batch Celery sang Kafka Stream-Native Ephemeral Ingestion
- **Vấn đề của Celery cũ:** Trước đây, hệ thống phụ thuộc vào Celery Worker và Celery Beat. Khi đồng bộ tài liệu, một master task thực hiện tải **toàn bộ thư mục Google Drive** về ổ đĩa cục bộ (`/app/data/inbox/gdrive`) thông qua `rclone sync`, sau đó mới tạo các task nhỏ (fan-out) để đọc file trên đĩa.
- **Hạn chế:** Với Corpus quy mô doanh nghiệp (hàng trăm GB đến 1TB+), việc mirror toàn bộ dữ liệu xuống local đĩa gây cạn kiệt dung lượng đĩa và tạo nút thắt cổ chai I/O.
- **Giải pháp Stream-Native:**
  - **Ephemeral Streaming (Nạp tạm thời):** `GDriveChangeDetector` chỉ gọi lệnh metadata `rclone lsjson` để lấy danh sách tên file, dung lượng và mã hash MD5 mà **không tải nội dung file**.
  - Khi phát hiện thay đổi, sự kiện `FileIngestEvent` được phát vào Kafka. `IngestWorker` nhận sự kiện sẽ dùng `rclone copyto` để tải **đúng 1 file đó** vào thư mục tạm, xử lý embedding và **xóa ngay file tạm khỏi ổ cứng**.
  - **Dung lượng đĩa đỉnh (Peak Disk Usage):** Chỉ xấp xỉ bằng `Concurrency × Kích_thước_file_lớn_nhất`, hoàn toàn độc lập với kích thước tổng của Google Drive Corpus.

### 2.2 Xử Lý Song Song Thực Sự & Gia Tốc GPU (Concurrency & GPU Acceleration)
- **Asyncio Concurrency (N=4):** Thay vì xử lý tuần tự từng thông điệp, `IngestWorker` sử dụng cơ chế kéo lô (`consumer.getmany(max_records=4)`) và bọc quá trình thực thi bằng `asyncio.Semaphore(ingest_max_concurrency=4)`.
- **Tối ưu hóa GPU Ollama:** Khi 4 luồng worker đồng thời bóc tách văn bản và gửi request `POST /api/embed` sang service `fpt-ollama`, container Ollama (được cấu hình qua biến `OLLAMA_NUM_PARALLEL=4` và tận dụng GPU Nvidia passthrough) sẽ thực thi tính toán ma trận embedding song song trên GPU VRAM, giúp tăng tốc độ nạp gấp nhiều lần so với CPU.

### 2.3 At-Least-Once Commit & Dead Letter Queue (DLQ)
- **Cam kết theo Lô (Commit-by-Batch):** Worker tắt auto-commit (`enable_auto_commit=False`). Offset của Kafka chỉ được commit khi **toàn bộ message trong lô (batch) đã được xử lý an toàn** (nạp thành công vào Qdrant hoặc đã chuyển tiếp sang DLQ).
- **Dead Letter Queue (DLQ):** Nếu tệp tin bị lỗi định dạng vĩnh viễn (lỗi PDF corrupt, sai mã hóa không thể parse sau số lần thử lại tối đa), sự kiện được đóng gói cùng thông tin lỗi đẩy sang topic `document-file-dlq`. Message gốc được commit để giải phóng luồng, tránh hiện tượng nghẽn lặp vô tận (Infinite Retry Loop).

### 2.4 Cơ Chế Tự Phục Hồi & Kiểm Soát Đồng Bộ (Self-Healing Reconciliation)
Để đảm bảo tính nhất quán tuyệt đối giữa Google Drive và Qdrant Vector DB, hệ thống triển khai cơ chế **Reconciliation kép** được bảo vệ bằng khoá Redis:

```text
Google Drive (MD5 Snapshot)  ──────┐
                                   ├──► [Đối chiếu & Kiểm tra điều kiện] ──► Phát Kafka Event
Qdrant Vector DB (Indexed Sources) ┘         │
                                             ├── 1. Khớp hash nhưng thiếu Vector trong Qdrant?
                                             │      └─► CHỈ nạp lại khi KHÔNG có Job chạy (not has_running)
                                             ├── 2. File đang được Worker xử lý?
                                             │      └─► Bỏ qua nhờ cờ gdrive:in_flight:{rel_path}
                                             └── 3. File đã xóa trên Drive nhưng còn Vector?
                                                    └─► CHỈ xóa Vector mồ côi khi KHÔNG in_flight
```

1. **Khóa chống lặp `in_flight`:** Ngay khi `scheduler` phát sự kiện cho một file, nó đặt khóa Redis `gdrive:in_flight:{rel_path}` (TTL 1 giờ). Nếu một file lớn (sách hàng ngàn trang) đang được nạp, các chu kỳ quét 20s tiếp theo sẽ tự động bỏ qua file này, ngăn ngừa lặp Job.
2. **Kiểm tra trạng thái Job đang chạy (`not has_running`):** Khi đối chiếu phát hiện một file có trên Drive nhưng thiếu vector trong Qdrant, hệ thống kiểm tra `job_store.has_running_jobs()`. Nếu đang có Job `running` hoặc `queued`, việc tự phục hồi (Self-healing re-ingestion) được tạm hoãn để tránh nạp chồng chéo với Job đang chạy.
3. **Dọn dẹp Vector mồ côi an toàn (Safe Orphan Purging):** Khi một tệp tin bị xóa trên Google Drive, hệ thống phát sự kiện `REMOVED` để xóa vector. Tuy nhiên, hệ thống kiểm tra thêm điều kiện `not in_flight`, bảo đảm không bao giờ xóa nhầm vector của một file đang trong quá trình nạp ban đầu.

### 2.5 Theo Dõi Trạng Thái Chi Tiết Từng File (Item-Level / File-Level Tracking)
Hệ thống lưu trạng thái vòng đời của từng file trong một Job vào Redis Hash `job_files:{job_id}`:
- **`queued`**: Sự kiện đã được phát vào Kafka, đang chờ Worker tiếp nhận.
- **`processing`**: Worker đã kéo sự kiện, đang tải file tạm và tính toán GPU embedding.
- **`processed`**: Nạp thành công vào Qdrant (dành cho file mới/xóa).
- **`updated`**: Cập nhật thành công vector mới cho file bị thay đổi nội dung.
- **`skipped`**: Bỏ qua do trùng checksum hoặc đã tồn tại hợp lệ.
- **`failed`**: Đã thử lại hết lượt và chuyển sang DLQ.

---

## 3. Cấu Hình & Schema Sự Kiện (Kafka Event Schema)

Sự kiện tiêu chuẩn `FileIngestEvent` được truyền qua Kafka Topic `document-file-events` có cấu trúc JSON như sau:

```json
{
  "doc_id": "c1a93b2e8d4f00112233445566778899",
  "source_path": "gdrive/J.F Kurose and K.W. Ross. Computer Networking A Top Down Approach.pdf",
  "change_type": "created",
  "remote_ref": "gdrive:J.F Kurose and K.W. Ross. Computer Networking A Top Down Approach.pdf",
  "job_id": "gdrive-sync-5a047398",
  "timestamp": "2026-07-26T23:03:40.630000+07:00"
}
```

- **`doc_id`**: Khóa MD5 duy nhất (băm từ `source_path`), dùng làm Partition Key trên Kafka và khóa ID trong Qdrant.
- **`source_path`**: Đường dẫn định danh định dạng `gdrive/{rel_path}`, giữ nguyên namespace để tra cứu nhanh.
- **`change_type`**: Một trong 3 trạng thái: `"created"`, `"modified"`, hoặc `"removed"`.
- **`remote_ref`**: Định danh nguồn remote cho `rclone copyto` (ví dụ: `gdrive:filename.pdf`).
- **`job_id`**: Định danh Job theo dõi tiến độ trên hệ thống API `/jobs`.

---

## 4. Chi Tiết Hoạt Động Của Các Worker Service

### 4.1 `fpt-scheduler` (`GDriveChangeDetector` + Evaluation Loop)
- **Quét Drive định kỳ (Mỗi 20 giây):** Thực thi lệnh rclone để lấy bảng băm MD5 từ Google Drive.
- **Tính toán khác biệt (`compute_changes`):** Đối chiếu bảng băm hiện tại với lịch sử trong Redis (`gdrive:seen`) và danh sách vector trong Qdrant (`get_all_sources`).
- **Phát sự kiện có kiểm soát:** Chỉ tạo Job ID (`gdrive-sync-xxxx`) khi có ít nhất 1 tệp bị thay đổi/thêm mới/xóa (`if total > 0`). Đánh dấu cờ `in_flight` và ghi trạng thái ban đầu `"queued"` vào `job_files:{job_id}`.
- **RAG Evaluation (Mỗi 900 giây):** Tự động kích hoạt chu kỳ chấm điểm RAG Triad sampled khi được cấu hình.

### 4.2 `fpt-ingest-worker` (`IngestWorker`)
- **Khởi tạo tự động:** Tự động gọi `qdrant.ensure_collection` để tạo collection `documents` (size 768, HNSW metric Cosine) khi khởi chạy.
- **Xử lý theo Lô Song Song:** Kéo tối đa `ingest_max_concurrency` (4) sự kiện, phân chia vào các luồng async bọc bởi Semaphore.
- **Quản lý Vòng đời File Tạm:** Tải tệp từ Google Drive về thư mục tạm cục bộ, tiến hành bóc tách (PDF/DOCX/PPTX), cắt chunk, tạo embedding và **xóa file tạm ngay trong khối `finally`** để giữ đĩa luôn sạch.
- **Tự động gỡ cờ & Cập nhật API:** Sau khi hoàn tất, gọi `_clear_in_flight()`, cập nhật trạng thái `"processed" | "skipped" | "failed" | "updated"` vào `job_files:{job_id}`, và tự động tất toán Job (`succeeded`/`failed`) khi mọi tệp đã hoàn thành.

### 4.3 `fpt-file-watcher` (`FileWatcher`)
- Giám sát thời gian thực thư mục cục bộ `/app/data/inbox` (trừ thư mục `gdrive/` do Rclone quản lý).
- Phát sự kiện `CREATED` / `MODIFIED` / `REMOVED` vào Kafka ngay khi có người dùng thả tệp trực tiếp vào hệ thống.

---

## 5. Bảo Đảm Tính Toàn Vẹn & Khả Năng Phục Hồi (Reliability & Fault Tolerance)

| Kịch Bản Sự Cố | Cơ Chế Bảo Vệ / Phục Hồi | Hành Vi Hệ Thống |
| :--- | :--- | :--- |
| **Worker Crash đang Ingest** | `enable_auto_commit=False` trên Kafka + TTL 1h trên cờ `in_flight` | Message chưa được commit sẽ tự động được Kafka giao lại cho Worker sống. Khóa `in_flight` hết hạn sẽ được giải phóng. |
| **Tệp tin PDF Corrupt / Lỗi Parser** | Retry Exponential Backoff (3 lần) + DLQ Topic `document-file-dlq` | Thử lại 3 lần không thành công, Worker ghi log lỗi, cập nhật trạng thái file `"failed"` và đẩy sang DLQ, tiếp tục lô tiếp theo. |
| **Lỗi Mạng Google Drive** | `rclone lsjson` / `rclone copyto` built-in retry + State Check | Lỗi lệnh Rclone không làm sập Scheduler, chu kỳ 20 giây sau sẽ tự động thử lại kết nối một cách nhẹ nhàng. |
| **Khởi Động Lại Hệ Thống (Reset DB)** | `Qdrant.ensure_collection` + `compute_changes()` Reconciliation | Collection tự động được tạo mới với tham số HNSW chuẩn, toàn bộ Corpus tự động nạp lại trơn tru mà không cần can thiệp thủ công. |
