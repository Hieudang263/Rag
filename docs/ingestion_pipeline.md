# Kiến Trúc Event-Driven Ingestion Pipeline

Tài liệu này trình bày chi tiết về kiến trúc nạp dữ liệu bất đồng bộ hướng sự kiện (**Event-Driven Ingestion Pipeline**) sử dụng **Apache Kafka (KRaft mode)**, **Rclone**, **Redis**, **Celery Workers** và **Qdrant Vector DB**.

---

## 1. Tổng Quan Kiến Trúc & Sơ Đồ Mermaid

Hệ thống được thiết kế phân tách rõ ràng làm 2 luồng truyền tải độc lập nhằm tối ưu hóa băng thông mạng và hiệu năng xử lý:

1. **Control/Metadata Stream (Luồng điều khiển nhẹ):** Truyền tải thông điệp sự kiện (Metadata JSON) qua Kafka.
2. **Data Stream (Luồng dữ liệu tệp nặng):** Tệp tin được ghi trực tiếp vào Shared Storage / S3 Bucket hoặc đồng bộ qua Rclone Connector và được Celery Worker chủ động tải về để xử lý nặng (OCR/Chunking/Embedding).

```mermaid
flowchart TD
    subgraph Multi_Sources["Nguồn dữ liệu (Data Sources)"]
        A1["REST API Ingress\n(FastAPI POST /ingest/run /event)"]
        A2["Database CDC\n(Debezium / Postgres WAL)"]
        A3["Cloud Storage Event\n(S3 / MinIO Webhook)"]
        A4["Google Drive Rclone Sync Connector\n(Rclone CLI / Celery Beat)"]
    end

    subgraph Control_Metadata_Stream["1. Control / Metadata Stream (Luồng sự kiện nhẹ)"]
        B1["Kafka Topic:\n'document-ingestion-events'"]
        B2["Kafka Consumer Service\n(aiokafka - At-Least-Once Commit)"]
        B3[("Redis Broker & Status Store\n(Lock + Metadata TTL 24h)")]
        B4["Dead Letter Queue Topic:\n'document-ingestion-dlq'"]
    end

    subgraph Heavy_Data_Stream["2. Heavy Data Stream (Luồng tệp dung lượng lớn)"]
        C1[("Shared Volume / Local Storage\n(/app/data/inbox/gdrive)")]
    end

    subgraph Worker_Execution_Tier["3. Celery Worker Execution Tier"]
        D1["Celery Master Task\n(Master Ingest / Fan-out)"]
        D2["Celery Worker Subtasks\n(Parse PDF/DOCX/OCR ➔ Chunk ➔ Embed)"]
        D3["Ollama Embedding Service\n(nomic-embed-text)"]
        D4[("Qdrant Vector Database\n(Dense + Sparse BM25)")]
    end

    %% Flow Control Stream
    A1 -- "Publish Event (Metadata JSON)" --> B1
    A2 -- "Publish CDC Event" --> B1
    A3 -- "Publish S3 Object Created Event" --> B1
    A4 -- "Publish GDrive Sync Event" --> B1

    B1 -- "Poll Message" --> B2
    B2 -- "Validate & Set Lock/Status" --> B3
    B2 -- "Enqueue Job" --> D1
    B2 -. "Message hỏng / Malformed JSON" .-> B4
    D1 -- "Commit Offset (Sau khi Enqueue thành công)" --> B2

    %% Flow Heavy Data Stream
    Multi_Sources -- "Sync via Rclone / Save File" --> C1
    C1 -- "Read File Content" --> D2
    D1 -- "Fan-out Subtasks" --> D2
    D2 -- "Generate Vector" --> D3
    D3 -- "Vector Points" --> D4
```

---

## 2. Lý Thuyết Nền Tảng (Core Theory)

### 2.1 Thay thế HTTP Đồng bộ (Synchronous) bằng Event Streaming (Asynchronous)
- **HTTP REST (Cũ):** Khi một hệ thống (ví dụ: S3 Webhook) muốn báo cho RAG biết có file mới, nó gọi API `POST` trực tiếp. API này phải đứng chờ xử lý xong mới trả về kết quả (gây Timeout) hoặc API tự gọi thẳng Celery (tạo sự liên kết cứng - Tight Coupling giữa API và Worker).
- **Kafka Event Streaming (Mới):** API chỉ đóng vai trò "cửa ngõ" (Ingress). Nó nhận request, ném thông điệp vào Kafka và lập tức trả về `202 Accepted` trong 10ms. Kafka sẽ giữ thông điệp đó, phá vỡ liên kết cứng giữa Producer (người gửi) và Consumer (người nhận). Hệ thống đạt được trạng thái **Decoupled (Phân tách hoàn toàn)** và **Fire-and-Forget**.

### 2.2 Event-Driven Streaming vs. Batch Polling Ingestion
- **Batch Polling (Cũ):** Hệ thống chủ động chạy định kỳ quét thư mục local. Dễ dẫn đến hiện tượng trễ dữ liệu (high latency) hoặc nghẽn mạng khi số lượng file tăng vọt (traffic spike).
- **Event-Driven Streaming (Mới):** Ngay khi có file mới hoặc bản ghi mới xuất hiện ở phía Producer, một event metadata nhẹ sẽ được phát vào Kafka Topic. Hệ thống phản ứng và xử lý gần như tức thì (**Sub-second Ingestion Latency**).

### 2.3 At-Least-Once Commit Semantics
Để đảm bảo **không bị mất mát dữ liệu (No Lost Event)** khi hệ thống gặp sự cố mạng hoặc Redis bị crash:
- `KafkaConsumerService` cấu hình `enable_auto_commit=False`.
- Consumer nhận message từ Kafka -> Kiểm tra hợp lệ -> Ghi status & Lock vào Redis -> Dispatch Celery Task.
- **Chỉ thực hiện `await consumer.commit()` SAU KHI Celery đã nhận task thành công**.
- Nếu bước ghi Redis hoặc Celery bị lỗi, exception sẽ được tung ra và message **KHÔNG** được commit offset. Kafka sẽ tự động giao lại message (re-delivery) khi kết nối khôi phục.

### 2.4 Dead Letter Queue (DLQ) Pattern
Đối với các message bị hỏng (Malformed JSON, sai định dạng schema, thiếu thông tin bắt buộc):
- Nếu cố gắng xử lý lại, consumer sẽ rơi vào vòng lặp vô tận (infinite retry loop) làm nghẽn toàn bộ luồng.
- **Giải pháp DLQ:** Consumer phát hiện message hỏng ➔ Đẩy nguyên trạng payload + lỗi sang topic `document-ingestion-dlq` ➔ Thực hiện `commit()` message gốc để giải phóng hàng chờ.

### 2.5 Kafka KRaft Mode (No Zookeeper)
- Sử dụng mô hình điều khiển **KRaft (Kafka Raft Metadata mode)** loại bỏ hoàn toàn sự phụ thuộc vào Zookeeper.
- Giúp giảm bộ nhớ RAM tiêu tốn, đơn giản hóa cấu hình container trong `docker-compose.yml` và tăng tốc độ khởi động cluster.

### 2.6 Backpressure Control & Scalability
- **Kafka Topic** hoạt động như một vùng đệm chịu tải (high-throughput buffer).
- Phân tách tốc độ phát tin nhắn của Producer và tốc độ tiêu thụ của Worker. Nếu lượng tài liệu đẩy vào tăng đột biến, Kafka sẽ giữ lại toàn bộ message an toàn trong log, Celery Worker sẽ tự động tiêu thụ theo đúng năng lực xử lý (Backpressure Control).

---

## 3. Cấu Hình & Các Trường Metadata Chuẩn

Một `DocumentIngestionEvent` tiêu chuẩn phát qua Kafka Topic `document-ingestion-events` có dạng JSON:

```json
{
  "event_type": "DocumentUploadedEvent",
  "job_id": "8f3b2a1c-99d8-4f12-a7e3-00e123456789",
  "source_type": "S3_HOOK",
  "file_path": "/app/data/inbox/Document-Ingestion-Pipeline.pdf",
  "sha256": "47edd6b440e135d64fa14621b2ccf5e...",
  "timestamp": "2026-07-22T10:50:00Z"
}
```

---

## 4. Cơ Chế Đồng Bộ Google Drive bằng Rclone & Reconciliation Engine

Tài liệu này mô tả chi tiết cơ chế đồng bộ dữ liệu từ Google Drive về hệ thống nội bộ (Ingestion Pipeline) bằng **Rclone**, kết hợp với **Namespace Isolation** và **Vector Reconciliation Engine**.

### 4.1 Kiến trúc Đồng bộ mới với Rclone
Thay thế cho thư viện Python API cũ, hệ thống hiện tại sử dụng công cụ chuẩn doanh nghiệp **Rclone CLI**:
- **Bảo mật & Cấu hình:** Mount file `./config/rclone.conf` từ host vào vị trí mặc định `/root/.config/rclone/rclone.conf:ro` trong container dưới dạng chỉ đọc (Read-Only).
- **Xuất định dạng tự động:** Sử dụng cờ `--drive-export-formats pdf,csv,docx,xlsx` để Rclone tự động convert các file Google Docs/Sheets sang định dạng chuẩn trước khi tải về.
- **Tối ưu hiệu năng:** Rclone chạy bằng Go đa luồng, tự động khôi phục truyền tải khi rớt mạng (Backoff Retry) và kiểm tra toàn vẹn dữ liệu qua checksum.

### 4.2 Namespace Isolation (Phân Mảnh Thư Mục)
Để tránh việc đồng bộ xóa nhầm các tài liệu được thả thủ công vào hệ thống, không gian lưu trữ đầu vào (`inbox`) được phân mảnh thành các namespace riêng biệt:

```text
data/inbox/
├── gdrive/       <-- Rclone chỉ thao tác duy nhất trong phạm vi thư mục này
├── manual/       <-- Dành cho người dùng đẩy file thủ công
├── s3/           <-- Dành cho AWS S3 / Cloud Storage khác
└── (file nạp trực tiếp)
```

### 4.3 Pre/Post-Sync Difference Tracking & Vector Purging
Để phát hiện chính xác các file đã bị xóa trên Google Drive nhằm giải phóng Vector DB (Qdrant):
1. **Pre-Sync Snaphot:** Trước khi gọi `rclone sync`, hệ thống ghi nhận tập hợp tất cả các file local đang tồn tại trong `data/inbox/gdrive/`.
2. **Rclone Execution:** Thực thi `rclone sync gdrive: <destination_path> --drive-root-folder-id <folder_id>`.
3. **Post-Sync Snapshot:** Ghi nhận lại tập hợp các file local sau khi đồng bộ xong.
4. **Deletion Reconciliation:** Lấy hiệu của 2 tập hợp (`Pre-Sync - Post-Sync`). Các file vắng mặt ở Post-Sync chính là các file đã bị xóa trên Google Drive.
5. **Purge Qdrant Vectors:** Hệ thống tự động duyệt qua tập hợp các file bị xóa và gọi `QdrantClient.delete_by_source(file_path)` để gỡ toàn bộ điểm vector tương ứng khỏi Qdrant DB.

### 4.4 Kích hoạt Ingestion Pipeline qua Kafka
Sau khi Rclone hoàn tất quá trình tải mới/cập nhật:
1. Hệ thống phát một `FolderIngestionRequested` event vào **Kafka Topic** `document-ingestion-events`.
2. Kafka Consumer bắt event và phân phối công việc cho Celery Worker tiến hành Parse ➔ Chunk ➔ Embed ➔ Index vào Qdrant.
