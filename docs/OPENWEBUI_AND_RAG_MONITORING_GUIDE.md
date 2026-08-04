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

### 3.1. Kết nối Model AI `hoibantron-rag-hybrid` vào OpenWebUI
Backend `fpt-api:8000` cung cấp 2 endpoints tương thích 100% với chuẩn OpenAI API:
- `GET /v1/models`: Trả về danh sách model.
- `POST /v1/chat/completions`: Xử lý hỏi đáp RAG Hybrid (Hỗ trợ Stream SSE).

#### Các bước cài đặt trên OpenWebUI:
1. Mở trình duyệt vào **`http://localhost:3000`**.
2. Nhấp vào nút **Settings (Cài đặt)** ở góc dưới bên trái -> Chọn **Admin Settings** -> Chọn **Connections**.
3. Tại phần **OpenAI API**, nhấp nút **`+` (Add Connection)**:
   - **API Base URL:** `http://fpt-api:8000/v1` (hoặc `http://host.docker.internal:8000/v1` / IP LAN).
   - **API Key:** `hoibantron`
4. Bấm nút **Verify Connection** (tải lại model) -> Báo màu xanh lá cây thành công.
5. Tại màn hình Chat chính, chọn Model **`hoibantron-rag-hybrid`** và bắt đầu trải nghiệm.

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

`POST /v1/chat/completions` trả citation theo **hai đường song song**, để hiện được
trên mọi phiên bản OpenWebUI:

1. **Citation native** — response (và một SSE chunk riêng khi stream) mang thêm
   trường `sources` + `citations` với shape OpenWebUI hiểu. Mỗi entry là **một
   chunk**, kèm `chunk_id`, `doc_id`, `score`. OpenWebUI render thành badge nguồn
   bấm-xem-được dưới câu trả lời.
2. **Footer markdown** — `RagService._append_citations_footer` chèn khối
   `📌 Trích dẫn` vào cuối `answer`. Đây là đường **đảm bảo luôn hiện**, kể cả khi
   phiên bản OpenWebUI đang dùng bỏ qua trường `sources`.

Kiểm tra nhanh citation thô:
```bash
curl -s localhost:8000/v1/chat/completions -H 'Content-Type: application/json' \
  -d '{"messages":[{"role":"user","content":"<câu hỏi>"}]}' \
  | jq '.sources[] | {name: .source.name, chunk: .metadata[0].chunk_id, score: .metadata[0].score}'
```

Nếu OpenWebUI đã hiện badge nguồn native, có thể tắt footer cho khỏi trùng bằng
cách truyền `include_footer=False` vào `RagService.ask()` trong `openai_compat.py`.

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
