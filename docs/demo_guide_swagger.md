# Hướng Dẫn Demo Qua Giao Diện Swagger UI

> **Dành cho ai?** Dành cho Giám khảo hoặc Product Owner muốn trải nghiệm hệ thống mà **không cần gõ lệnh Terminal**.
> Toàn bộ các bước trong `demo_guide.md` đều có thể thực hiện thay thế bằng Swagger UI tại:
> 👉 **`http://localhost:8000/docs`**

---

## Điều kiện tiên quyết

Đảm bảo Docker đang chạy đầy đủ:
```bash
docker compose up -d
```
Sau đó mở trình duyệt (Chrome / Edge / Firefox) trên **Windows** và vào địa chỉ:
**`http://localhost:8000/docs`**

---

## Cách sử dụng Swagger UI

Với mỗi API muốn thử:
1. Click vào thanh API đó để mở rộng.
2. Nhấn nút **`Try it out`** (góc trên phải).
3. Điền các tham số vào các ô nhập.
4. Nhấn nút **`Execute`** (màu xanh dương).
5. Đọc kết quả ở phần **Response body** phía dưới.

---

## Bước 1: Kiểm tra sức khỏe hệ thống

### 1A. Kiểm tra tổng thể (Readiness Check)
- Tìm API: **`GET /ready`**
- Nhấn **Try it out** → **Execute**
- Kết quả mong đợi: JSON có `"status": "ok"` và `"qdrant"`, `"ollama"` đều `true`.

### 1B. Kiểm tra chi tiết kèm độ trễ (Latency)
- Tìm API: **`GET /health/detailed`**
- Nhấn **Try it out** → **Execute**
- Kết quả mong đợi: JSON có `"latency_ms"` của Qdrant và Ollama, cả 2 đều `"ok": true`.

---

## Bước 2: Xem trước nội dung file (Smart Parser & OCR)

### 2A. Xem danh sách tất cả file trong inbox
- Tìm API: **`GET /ingest/preview`**
- Nhấn **Try it out** → **Execute** (không cần điền tham số `source`)
- Kết quả mong đợi: JSON chứa danh sách tất cả file và độ dài ký tự của từng file.

### 2B. Xem trước nội dung một file cụ thể
- Tìm API: **`GET /ingest/preview`**
- Nhấn **Try it out**
- Trong ô `source`, điền tên file (ví dụ: `test_rules.csv`)
- Nhấn **Execute**
- Kết quả mong đợi: JSON trả về nội dung đã trích xuất của file đó.

> 💡 **Demo thú vị:** Nhập tên file ảnh như `20211124_134735260_iOS.jpg` để thấy kết quả OCR nhận diện chữ viết từ ảnh.

> ⚠️ **Demo ảo giác OCR:** Nhập tên file ảnh chụp cảnh vật như `z4698628008160_...jpg` để thấy Tesseract "ảo giác" nhận nếp áo thành ký tự rác.

---

## Bước 3: Ước tính trước khi nạp (Dry-run Mode)

- Tìm API: **`POST /ingest/run`**
- Nhấn **Try it out**
- Trong ô `dry_run`, chọn giá trị **`true`**
- Nhấn **Execute**
- Kết quả mong đợi: JSON có 7 trường dự báo:
  - `files_new` — Số file mới sẽ được nạp
  - `files_skipped_duplicate` — Số file trùng nội dung sẽ bỏ qua
  - `files_to_update` — Số file đã sửa nội dung sẽ cập nhật lại
  - `estimated_chunks` — Tổng số đoạn vector sẽ tạo ra
  - `vectors_to_create` / `vectors_to_delete` — Số vector thay đổi
  - `dry_run: true` — Chứng minh không ghi gì vào Qdrant

---

## Bước 4: Nạp tài liệu thật + Demo Folder Lock

### 4A. Kích hoạt nạp tài liệu
- Tìm API: **`POST /ingest/run`**
- Nhấn **Try it out**
- Để ô `dry_run` ở giá trị **`false`** (mặc định)
- Nhấn **Execute**
- Kết quả mong đợi: JSON có `"job_id"` và `"status": "queued"`.
- **Copy lại `job_id`** để dùng ở bước sau.

### 4B. Demo Folder Lock (Gọi ngay lập tức lần thứ 2)
- **Ngay lập tức**, nhấn **Execute** thêm một lần nữa (không thay gì)
- Kết quả mong đợi: HTTP **409 Conflict** với `"detail": "A job is already running for this folder."`
- Đây là tính năng **Folder Lock** ngăn chặn nạp trùng lặp.

### 4C. Theo dõi tiến độ Job
- Tìm API: **`GET /jobs/{job_id}`**
- Nhấn **Try it out**
- Trong ô `job_id`, paste `job_id` đã copy ở bước 4A
- Nhấn **Execute** vài lần để thấy `status` chuyển từ `queued` → `running` → `succeeded`
- Kết quả mong đợi cuối: `"status": "succeeded"`, `docs_processed` = số file trong inbox.

---

## Bước 5: Tìm kiếm ngữ nghĩa (Vector Search)

- Tìm API: **`GET /search`**
- Nhấn **Try it out**
- Trong ô `q`, nhập câu hỏi tiếng Việt (ví dụ: `quy định đi trễ`)
- Trong ô `top_k`, nhập `3`
- Nhấn **Execute**
- Kết quả mong đợi: Mảng JSON sắp xếp `score` giảm dần, mỗi phần tử có:
  - `source_file` — Tên file nguồn
  - `score` — Độ tương đồng Cosine (càng gần 1.0 càng giống)
  - `excerpt` — Đoạn trích văn bản gốc (≤200 ký tự)

> ⚠️ **Lưu ý:** Swagger tự động mã hóa URL đúng chuẩn, không cần lo về ký tự tiếng Việt.

---

## Bước 6: Nạp thông minh — Chống trùng & Cập nhật

> **🎯 Ý nghĩa tính năng:** Giúp hệ thống không nạp trùng dữ liệu cũ (tiết kiệm tài nguyên) và tự động ghi đè, làm mới dữ liệu khi người dùng sửa nội dung file.

### 6A. Nạp lại y nguyên (không sửa gì) → Phải SKIP
1. Tìm API: **`POST /ingest/run`**
2. Nhấn **Try it out** $\rightarrow$ Để `dry_run = false` $\rightarrow$ Nhấn **Execute**.
3. Hệ thống trả về một `job_id` mới (ví dụ: `abc-123`). Hãy copy mã này.
4. Cuộn xuống API **`GET /jobs/{job_id}`** $\rightarrow$ Nhấn **Try it out** $\rightarrow$ Dán `job_id` vừa copy $\rightarrow$ Nhấn **Execute**.
5. Đợi status chuyển thành `succeeded`.
6. **Kết quả mong đợi:**
   - `"docs_skipped"` = tổng số file trong thư mục (ví dụ: `11` hoặc `12`)
   - `"docs_processed"` = `0` (không có file nào cần nhúng lại)
   - `"docs_updated"` = `0`

---

### 6B. Sửa nội dung file → Phải UPDATE (Ghi đè vector mới)
Để giả lập việc sửa tài liệu, bạn chạy lệnh sau trên Terminal để sửa nội dung file `demo_incremental.txt`:
```bash
echo "Da sua noi dung sang phien ban 2 hoan toan khac." > data/inbox/demo_incremental.txt
```

Sau khi sửa file xong, quay lại giao diện **Swagger UI**:
1. Tìm API: **`POST /ingest/run`** $\rightarrow$ Nhấn **Try it out** $\rightarrow$ **Execute** (dry_run = false).
2. Copy `job_id` mới vừa sinh ra.
3. Cuộn xuống API **`GET /jobs/{job_id}`** $\rightarrow$ Nhấn **Try it out** $\rightarrow$ Dán `job_id` $\rightarrow$ Nhấn **Execute**.
4. **Kết quả mong đợi:**
   - `"docs_updated"` = `1` (nhận diện được file `demo_incremental.txt` đã đổi nội dung và cập nhật).
   - `"docs_skipped"` = tổng số file còn lại (đều được giữ nguyên).
   - `"docs_processed"` = `0` (không phải file mới hoàn toàn).

---

### 6C. Kiểm chứng Version và Metadata trong Qdrant Dashboard
Bạn mở trình duyệt truy cập:
👉 **`http://localhost:6333/dashboard`**

1. Click vào Collection **`documents`** ở cột bên trái $\rightarrow$ Click vào tab **`Points`** ở trên.
2. Tìm điểm vector thuộc về file `demo_incremental.txt`.
3. Quan sát phần **Payload** của điểm đó:
   - Bạn sẽ thấy giá trị `"version"` đã được tăng lên thành **`2`** (thể hiện đã qua 2 lần cập nhật).
   - Giá trị `"content_hash"` đã được thay đổi bằng mã băm của nội dung mới.
   - Các điểm vector của phiên bản cũ (version 1) đã được hệ thống tự động xóa sạch để tránh "mồ côi" trong database.

---

## Bước 7: Phục hồi Job thất bại (Retry API)

> ⚠️ Bước tắt/bật Ollama phải dùng Terminal. Các bước gọi API dùng Swagger.

**7.1 — Tạo Job thất bại (Terminal):**
```bash
docker compose stop ollama
curl -X DELETE http://localhost:6333/collections/documents
```

**7.2 — Kích hoạt nạp (Swagger):**
- **`POST /ingest/run`** → Execute → Copy job_id

**7.3 — Chờ ~10 giây, kiểm tra (Swagger):**
- **`GET /jobs/{job_id}`** → Mong đợi: `"status": "failed"`

**7.4 — Khôi phục Ollama (Terminal):**
```bash
docker compose start ollama
```

**7.5 — Gọi Retry (Swagger):**
- Tìm API: **`POST /jobs/{job_id}/retry`**
- Nhấn **Try it out**
- Trong ô `job_id`, paste job_id bị failed
- Nhấn **Execute**
- Kết quả mong đợi: JSON có `"new_job_id"` với prefix `retry-xxxx-...`

**7.6 — Theo dõi Job retry mới (Swagger):**
- **`GET /jobs/{new_job_id}`** → Mong đợi: `"status": "succeeded"`

**7.7 — Xác minh Immutable Logs (Swagger):**
- **`GET /jobs`** filter `status=failed` → Job cũ vẫn còn, không bị xóa.
- **`GET /jobs`** filter `status=succeeded` → Job retry mới hiện `succeeded`.

---

## Bước 8: Kiểm tra danh sách Jobs (Jobs API)

### 8A. Xem tất cả Job gần đây
- Tìm API: **`GET /jobs`**
- Nhấn **Try it out** → **Execute**
- Kết quả mong đợi: JSON có `total_count`, `items[]` liệt kê lịch sử Job.

### 8B. Lọc theo trạng thái
- **`GET /jobs`** → **Try it out**
- Trong ô `status`, chọn `succeeded` → **Execute**
- Kết quả mong đợi: Chỉ hiện các Job đã thành công.

### 8C. Phân trang
- `limit=2`, `offset=0` → thấy 2 Job đầu tiên.
- `offset=2` → thấy 2 Job tiếp theo.

---

## Bước 9: Giám sát Worker qua Flower (Celery Monitoring)

> **🎯 Đang demo tính năng:** Bảng điều khiển **Flower** hiển thị số worker đang hoạt động, hàng đợi task, lịch sử task (succeeded/failed) và **traceback** chi tiết khi task lỗi.

Trực quan hóa hệ thống phân tán qua giao diện web:

1. Mở trình duyệt và truy cập: **`http://localhost:5555`**
2. Đăng nhập với tài khoản: **admin / admin123**
3. **Quan sát khi nạp tài liệu bình thường:**
   - Khi bạn bấm `POST /ingest/run` trên Swagger, hãy chuyển ngay qua tab Flower.
   - Bạn sẽ thấy task cha `ingest_task` và các task con `ingest_file_subtask` chớp nháy màu **VÀNG (STARTED)** rồi chuyển sang **XANH (SUCCESS)**.
4. **Quan sát khi có lỗi (ví dụ Ollama sập ở Bước 7):**
   - Task sẽ hiện màu đỏ **FAILURE**.
   - Bạn click trực tiếp vào task đó để xem log traceback lỗi (ví dụ: Timeout / Connection Refused) từ xa mà không cần phải ssh vào Docker xem log.

---

## Bảng tóm tắt tất cả API trong Swagger

| Bước Demo | Phương thức | Endpoint | Tham số quan trọng |
|---|---|---|---|
| Sức khỏe | GET | `/ready` | — |
| Sức khỏe chi tiết | GET | `/health/detailed` | — |
| Preview file | GET | `/ingest/preview` | `source` (tùy chọn) |
| Dry-run ước tính | POST | `/ingest/run` | `dry_run=true` |
| Nạp thật | POST | `/ingest/run` | `dry_run=false` |
| Xem tiến độ Job | GET | `/jobs/{job_id}` | `job_id` |
| Tìm kiếm | GET | `/search` | `q`, `top_k` |
| Retry Job | POST | `/jobs/{job_id}/retry` | `job_id` (failed) |
| Danh sách Jobs | GET | `/jobs` | `status`, `limit`, `offset` |

---

> 💡 **Mẹo:** Swagger tự sinh ra lệnh `curl` tương đương cho mỗi request bạn chạy.
> Bạn có thể copy những lệnh đó sang terminal để tái sử dụng hoặc tích hợp vào script tự động.
