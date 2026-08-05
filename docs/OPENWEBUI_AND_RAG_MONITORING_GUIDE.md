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
