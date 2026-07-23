# Kiến Trúc Kafka Event-Driven Ingestion Pipeline

Tài liệu này trình bày chi tiết về kiến trúc nạp dữ liệu bất đồng bộ hướng sự kiện (**Event-Driven Ingestion Pipeline**) sử dụng **Apache Kafka (KRaft mode)**, **Redis**, **Celery Workers** và **Qdrant Vector DB**.

---

## 1. Tổng Quan Kiến Trúc & Sơ Đồ Mermaid

Hệ thống được thiết kế phân tách rõ ràng làm 2 luồng truyền tải độc lập nhằm tối ưu hóa băng thông mạng và hiệu năng xử lý:

1. **Control/Metadata Stream (Luồng điều khiển nhẹ):** Truyền tải thông điệp sự kiện (Metadata JSON) qua Kafka.
2. **Data Stream (Luồng dữ liệu tệp nặng):** Tệp tin được ghi trực tiếp vào Shared Storage / S3 Bucket và được Celery Worker chủ động tải về để xử lý nặng (OCR/Chunking/Embedding).

```mermaid
flowchart TD
    subgraph Multi_Sources["Nguồn dữ liệu (Data Sources)"]
        A1["REST API Ingress\n(FastAPI POST /ingest/run /event)"]
        A2["Database CDC\n(Debezium / Postgres WAL)"]
        A3["Cloud Storage Event\n(S3 / MinIO Webhook)"]
        A4["Google Drive Sync Connector\n(Service Account / Celery Beat)"]
    end

    subgraph Control_Metadata_Stream["1. Control / Metadata Stream (Luồng sự kiện nhẹ)"]
        B1["Kafka Topic:\n'document-ingestion-events'"]
        B2["Kafka Consumer Service\n(aiokafka - At-Least-Once Commit)"]
        B3[("Redis Broker & Status Store\n(Lock + Metadata TTL 24h)")]
        B4["Dead Letter Queue Topic:\n'document-ingestion-dlq'"]
    end

    subgraph Heavy_Data_Stream["2. Heavy Data Stream (Luồng tệp dung lượng lớn)"]
        C1[("Shared Volume / S3 Storage\n(/app/data/inbox)")]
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
    Multi_Sources -- "Upload / Save File" --> C1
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

## 4. Cơ Chế Đồng Bộ Google Drive (Namespace Isolation)

Tài liệu này mô tả chi tiết cơ chế đồng bộ dữ liệu từ Google Drive về hệ thống nội bộ (Ingestion Pipeline) được kích hoạt thông qua Kafka. Cơ chế này được thiết kế để giải quyết triệt để bài toán: **Đồng bộ tự động làm mất mát các dữ liệu được đẩy vào thủ công**.

### Vấn đề Cũ (Strict Mirror Sync)
Ban đầu, hệ thống sử dụng thuật toán **Strict Mirror Sync** áp dụng lên toàn bộ thư mục `/data/inbox`.
- Quá trình đồng bộ sẽ so sánh danh sách file trên Google Drive với toàn bộ file vật lý đang có trong `inbox`.
- Bất cứ file nào nằm trong `/data/inbox` nhưng **không tồn tại** trên Google Drive đều bị coi là "rác" và bị xóa sạch khỏi ổ cứng cũng như xóa Vector lưu trong Qdrant.
- **Hệ lụy:** Khi người dùng thả file thủ công (manual) vào `/data/inbox`, ở chu kỳ đồng bộ Google Drive tiếp theo, các file thủ công này sẽ bị xóa mất hoàn toàn.

### Giải Pháp Hiện Tại: Namespace Isolation (Phân Mảnh Thư Mục)

Để khắc phục, chúng tôi áp dụng cơ chế **Namespace Isolation**:
Chia nhỏ không gian lưu trữ đầu vào (`inbox`) thành các "ngăn" (namespace) riêng biệt theo từng nguồn (source).

#### Cấu trúc Thư Mục Mới
```text
data/inbox/
├── gdrive/       <-- Nơi luồng Google Drive Sync hoạt động
├── manual/       <-- Dành cho người dùng đẩy file thủ công
├── s3/           <-- Dành cho AWS S3 (Mở rộng sau này)
└── (các file nạp trực tiếp)
```

#### Cách Thuật Toán Đồng Bộ Hoạt Động
1. Luồng Google Drive Sync được cấp phát một `destination_path` bị khóa cứng vào bên trong thư mục `gdrive/` (`/data/inbox/gdrive`).
2. Quá trình tải file (Download) chỉ diễn ra bên trong `gdrive/`.
3. Thuật toán Dọn Rác (`_reconcile_deletions`) được tái kích hoạt. Tuy nhiên, nó chỉ được phép quét và so sánh dữ liệu **bên trong ranh giới** thư mục `gdrive/`.
4. Mọi dữ liệu do người dùng đưa vào `manual/` hoặc ném trực tiếp ngoài `inbox/` đều nằm ngoài tầm quét của luồng dọn rác và được **bảo vệ an toàn tuyệt đối**.

#### Cơ Chế Ingestion Pipeline (Nạp Tài Liệu) và Kafka
Mặc dù dữ liệu bị phân mảnh thành nhiều thư mục con, tiến trình Ingestion Pipeline cốt lõi vẫn không hề bị ảnh hưởng và được tự động kích hoạt nhờ vào **Kafka**:
1. Ngay sau khi quá trình đồng bộ tải file hoặc dọn rác hoàn tất, hệ thống sẽ đẩy một sự kiện (event) vào **Kafka Topic** (ví dụ: `document-ingestion-events`).
2. Thông điệp này chứa đường dẫn tĩnh (target_dir) trỏ thẳng vào thư mục `/data/inbox/gdrive/`.
3. Worker Consumer của Kafka (ở nền) sẽ bắt được sự kiện này, và tự động gọi luồng Ingestion.
4. Trong `reader_service.py`, thuật toán nạp file sử dụng hàm quét đệ quy `rglob("*")` quét trên gốc `/data/inbox` (hoặc `/data/inbox/gdrive`).
5. Do đó, hệ thống lập tức tự động lùng sục ra các file mới tải về và nạp toàn bộ vào Vector DB một cách đồng nhất, hoàn toàn tự động từ A-Z mà không cần tác động thủ công.

#### Tổng Kết
Với kiến trúc này, hệ thống hiện tại đảm bảo 2 yếu tố:
1. Google Drive vẫn duy trì được tính năng Mirror Sync "sạch sẽ" (Xóa file trên mây thì file local tự động biến mất theo).
2. Tích hợp tốt với các luồng nạp dữ liệu từ nguồn khác (Upload API, Manual File Drop) mà không bao giờ xảy ra xung đột hay xóa nhầm dữ liệu.
