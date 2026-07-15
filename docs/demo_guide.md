# Báo Cáo Demo & Hướng Dẫn Nghiệm Thu Dự Án (Dành Cho Product Owner)

Tài liệu này được biên soạn bởi Đội ngũ Phát triển nhằm trình bày tổng thể những gì đã làm được, giúp Product Owner (PO) và Giám khảo dễ dàng hiểu rõ cấu trúc hệ thống, cách thức vận hành và quy trình kiểm thử của sản phẩm **Document Ingestion Pipeline**.

> **🌟 ĐIỂM NHẤN ĐẶC BIỆT (OVER-DELIVERY):**
> Dù tiến độ lý thuyết mới ở Sprint 2, nhưng thực tế mã nguồn hiện tại đã hoàn thiện sớm và bao phủ luôn cả các yêu cầu kỹ thuật khắt khe của **Sprint 3 (Async Jobs)**, **Sprint 5 (Readiness)** và **Sprint 6 (Reliability Hardening)** trong Tài liệu Yêu cầu Dự án (PDF).

---

## 1. Context (Bối cảnh dự án & Giải pháp)

Trong các hệ thống RAG (Hỏi đáp trên tài liệu nội bộ), bước đầu tiên và quan trọng nhất là **đọc và chuẩn hóa dữ liệu** (Ingestion Pipeline). Nếu dữ liệu đầu vào rác, AI sẽ trả lời sai lệch. Hệ thống của chúng ta giải quyết các bài toán thực tế sau:

*   **Xử lý đa dạng định dạng:** Đọc mượt mà `.txt`, `.md`, `.pdf`, `.docx`, `.csv` và các định dạng hình ảnh.
*   **OCR Fallback thông minh:** Khi gặp bản scan hoặc ảnh chụp, hệ thống **tự động** chuyển sang nhận diện chữ viết (OCR) bằng Tesseract.
*   **Chuẩn hóa Tiếng Việt (NFC):** Xử lý triệt để các ký tự tiếng Việt dạng tổ hợp (ví dụ: `a` + `́` -> `á`), giúp việc tìm kiếm vector sau này chính xác 100%.
*   **UI-Ready Chunking:** Ghi nhớ chính xác tọa độ chữ (`char_start`, `char_end`), sẵn sàng cho tính năng highlight (bôi vàng) văn bản gốc trên giao diện Frontend sau này.
*   **Xử lý Bất đồng bộ (Asynchronous):** Nạp hàng trăm file dung lượng lớn không bị treo nhờ kiến trúc phân tán của **Celery** + **Redis** (mô hình Chord).
*   **Độ tin cậy Doanh nghiệp (Distributed Hardening):** Khóa thư mục (Folder Lock) chống chạy trùng, Deduplication chống mất data khi worker crash, và API Retry phục hồi an toàn.

---

## 2. Objective (Mục tiêu phiên bản hiện tại)

Phiên bản **v0.1** tập trung hoàn thành các mục tiêu cốt lõi:
1.  **Dựng nền tảng Ingestion Pipeline:** Nạp file -> Trích xuất (Parser/OCR) -> Cắt nhỏ (Chunking) -> Vector hóa (Ollama) -> Lưu trữ (Qdrant).
2.  **Hệ thống Giám sát (Job System):** Trả về `job_id` ngay lập tức, cho phép Client quét (polling) tiến độ xử lý theo thời gian thực (real-time).
3.  **Cơ chế Phục hồi (Retry System):** Hỗ trợ chạy lại các tác vụ lỗi một cách an toàn, giữ nguyên lịch sử hệ thống (Immutable Logs).

---

## 3. Kịch Bản Demo Trực Tiếp (Live Demo Scenario)

> **Lưu ý cho người demo:** Các bước được sắp xếp theo luồng dữ liệu tự nhiên — từ kiểm tra hạ tầng → xem trước dữ liệu → ước tính → nạp thật → tìm kiếm → kiểm thử lỗi → giám sát. Không bỏ bước hoặc đổi thứ tự.

---

### Bước 1: Khởi động & Kiểm tra sức khỏe (Sprint 1 & Sprint 5)

Để đảm bảo hệ thống ở trạng thái hoàn toàn sạch sẽ, không bị ảnh hưởng bởi dữ liệu cũ, thực hiện dọn dẹp trước khi khởi động:

```bash
# 1. Tắt toàn bộ hệ thống
docker compose down

# 2. Xóa sạch các volume dữ liệu cũ (giữ lại fptwsl_ollama_models để tránh tải lại AI model)
docker volume rm fptwsl_qdrant_storage fptwsl_redis_data fptwsl_flower_data

# 3. Khởi động và build lại toàn bộ Stack
docker compose up --build -d
```

#### A. Kiểm tra trạng thái sẵn sàng qua API Gateway (FastAPI)
```bash
# Kiểm tra Readiness (Qdrant, Ollama và AI Model đã sẵn sàng chưa - Timeout 3s)
curl http://localhost:8000/ready

# Kiểm tra chi tiết & đo độ trễ (Latency) tới Qdrant và Ollama - Timeout 5s
curl http://localhost:8000/health/detailed
```

#### B. Kiểm tra sức khỏe từng dịch vụ riêng lẻ (Chẩn đoán thủ công)
```bash
# Kiểm tra Vector Database Qdrant
curl http://localhost:6333/healthz

# Kiểm tra AI Model Ollama (cổng 11434 không map ra ngoài để bảo mật)
docker exec fpt-ollama ollama list
# Mong đợi: thấy llama3.2:latest và nomic-embed-text:latest

# Kiểm tra Redis Broker
docker exec fpt-redis redis-cli ping
# Mong đợi: PONG

# Kiểm tra Celery Worker đang lắng nghe hàng đợi
docker exec fpt-worker celery -A app.core.celery_app status
```

---

### Bước 2: Xem trước nội dung (Smart Parser & OCR)

Đưa các loại tài liệu (PDF, ảnh hóa đơn, Word, CSV) vào thư mục `data/inbox/`. Gọi API preview để thấy khả năng bóc tách đa định dạng — **không cần nạp thật, không tốn tài nguyên**.

```bash
# Xem danh sách toàn bộ file đã sẵn sàng để bóc tách
curl -s http://localhost:8000/ingest/preview

# Xem trước file CSV (structured data)
curl -s 'http://localhost:8000/ingest/preview?source=test_rules.csv'

# Xem trước file PDF (có thể kích hoạt OCR nếu là PDF scan)
curl -s 'http://localhost:8000/ingest/preview?source=VNG_D2_TTNT_HK253_2026-06-17.pdf.pdf.pdf'

# Xem trước hình ảnh chụp có chứa chữ (kích hoạt Tesseract OCR)
curl -s 'http://localhost:8000/ingest/preview?source=20211124_134735260_iOS.jpg'
```

> ⚠️ **Demo "Ảo giác OCR" (hiện tượng thú vị):** Tesseract được tối ưu cho tài liệu văn bản. Nếu cố tình đẩy ảnh chụp phong cảnh hoặc chân dung người, AI sẽ "ảo giác" và nhận diện nếp nhăn áo/chi tiết nền thành ký tự rác.
> ```bash
> curl -s 'http://localhost:8000/ingest/preview?source=z4698628008160_404f0a405ae01814bc4a830897bc13c0.jpg'
> ```

---

### Bước 3: Ước tính trước khi nạp (Dry-run Mode — Sprint 2, task 2.6)

> **🎯 Đang demo tính năng:** `dry_run=true` chạy **đủ** pipeline (đọc → chunk → embed thật) để **ước tính** số liệu, nhưng **KHÔNG** ghi vào Qdrant. Dùng để xem trước "nếu ingest thì sẽ tạo bao nhiêu vector" mà không gây tác dụng phụ.

```bash
# Đếm số vector TRƯỚC khi dry-run (phải là 0 nếu chưa ingest lần nào)
curl -s -X POST http://localhost:6333/collections/documents/points/count \
  -H 'Content-Type: application/json' -d '{"exact":true}'
```

```bash
# Gọi dry-run — đủ 7 trường dự báo
curl -s -X POST 'http://localhost:8000/ingest/run?dry_run=true' | python3 -m json.tool
```
*Kết quả mong đợi: JSON gồm `estimated_chunks`, `files_new`, `files_skipped_duplicate`, `files_to_update`, `vectors_to_create`, `vectors_to_delete`, `dry_run: true`.*

```bash
# Đếm lại số vector SAU khi dry-run → PHẢI KHÔNG ĐỔI (vẫn là 0)
curl -s -X POST http://localhost:6333/collections/documents/points/count \
  -H 'Content-Type: application/json' -d '{"exact":true}'
```
*Chứng minh: dry-run không có bất kỳ side-effect nào.*

---

### Bước 4: Nạp tài liệu thật + Demo Khóa Thư Mục (Sprint 2 & Sprint 6)

Đây là bước **nạp thật** lần đầu tiên. Kết hợp demo luôn tính năng **Folder Lock** để chứng minh hệ thống không bị quá tải khi 2 người cùng bấm nút.

**4.1 — Kích hoạt nạp tài liệu:**
```bash
curl -X POST http://localhost:8000/ingest/run
# Copy lại job_id trả về
```

**4.2 — Ngay lập tức bắn thêm 1 lần nữa (trong vòng vài giây):**
```bash
curl -X POST http://localhost:8000/ingest/run
# Mong đợi: 409 Conflict — "A job is already running for this folder."
```
*Lệnh thứ 2 bị từ chối ngay lập tức. Hệ thống tự động bảo vệ, không cần can thiệp thủ công.*

**4.3 — Theo dõi tiến độ job:**
```bash
curl -s http://localhost:8000/jobs/<job_id> | python3 -m json.tool
# Chạy lại lệnh này vài lần để thấy status chuyển từ "queued" → "running" → "succeeded"
```
*Kết quả mong đợi khi hoàn thành: `"status": "succeeded"`, `docs_processed` bằng số file trong `data/inbox/`.*

**4.4 — (Tùy chọn) Chạy E2E script tự động thay vì bước thủ công trên:**
```bash
bash scripts/test_e2e_async.sh
```
*Script tự gọi API, lấy job_id và polling tự động mỗi 2 giây. Kết thúc bằng dòng xanh `[PASS]`.*

---

### Bước 5: Tìm kiếm ngữ nghĩa (Vector Search — Sprint 2, task 2.7)

> **🎯 Đang demo tính năng:** Dense retrieval — nhập câu hỏi, hệ thống embed qua Ollama, tìm các chunk gần nghĩa nhất trong Qdrant và trả về **kèm trích dẫn** (source_file, score, excerpt).

**Điều kiện:** đã ingest thành công ở Bước 4.

```bash
# Tìm kiếm với câu hỏi tiếng Việt (đổi câu theo nội dung tài liệu đã nạp)
curl -s -G 'http://localhost:8000/search' \
  --data-urlencode 'q=công ty làm về lĩnh vực gì' \
  --data-urlencode 'top_k=3' | python3 -m json.tool
```
*Kết quả mong đợi: mảng JSON sắp xếp score giảm dần, mỗi phần tử gồm `chunk_id`, `source_file`, `score`, `excerpt` (≤200 ký tự), `metadata`.*

> ⚠️ **Bắt buộc dùng `-G --data-urlencode`** khi câu hỏi có dấu cách hoặc tiếng Việt. Nhét thẳng vào URL sẽ gây lỗi format và trả về rỗng.

```bash
# Chứng minh xử lý biên — khi kho rỗng phải trả [] không lỗi 500
# (Chỉ chạy demo này khi collection chưa có vector)
curl -s -G 'http://localhost:8000/search' --data-urlencode 'q=bất kỳ' | python3 -m json.tool
# Mong đợi: []
```

#### B. (Khuyên dùng) Giao diện terminal trực quan — Không dùng JSON thô

Để in ra Tiếng Việt có dấu chuẩn xác và có thanh màu phần trăm độ liên quan trực quan (nhìn gọn giống Google, không bị rối mắt bởi các thẻ JSON thô của API), hãy sử dụng script:

```bash
# Cú pháp: bash scripts/test_search.sh "[câu hỏi]" [số kết quả top_k]
bash scripts/test_search.sh "công ty làm về lĩnh vực gì" 3
```

**Cách hoạt động & Ý nghĩa đầu ra:**
- **Thanh đo độ liên quan (████░░░░):** Quy đổi điểm tương đồng (Cosine Similarity Score) từ số thập phân sang phần trăm trực quan. Nếu `>= 70%` hiện màu xanh lá (`Rất liên quan`), `>= 45%` hiện màu vàng (`Liên quan`), và dưới đó hiện màu đỏ (`Ít liên quan`).
- **Trích dẫn Tiếng Việt:** Chuyển đổi mã Unicode thô (`\uXXXX`) thành chữ Tiếng Việt có dấu chuẩn, tự động căn lề xuống dòng đẹp đẽ để Giám khảo dễ dàng đọc và đánh giá.


---

### Bước 6: Nạp thông minh — Chống trùng & Cập nhật (Incremental / Dedup — Sprint 2, task 2.5)

> **🎯 Đang demo tính năng:** Hệ thống nhận dạng file theo **nội dung (sha256)**, không theo tên. Nạp lại file **không đổi** → **bỏ qua** (skip); nạp file **đã sửa nội dung** → **xóa vector cũ, nạp lại**.

**6.1 — Tạo file mới & nạp lần đầu:**
```bash
echo "Đây là tài liệu demo incremental, phiên bản 1." > data/inbox/demo_incremental.txt
curl -s -X POST http://localhost:8000/ingest/run
# Copy lại job_id
```
```bash
curl -s http://localhost:8000/jobs/<job_id> | python3 -m json.tool
# Mong đợi: docs_processed tăng 1
```

**6.2 — Nạp LẠI y nguyên (không sửa gì) → phải SKIP:**
```bash
curl -s -X POST http://localhost:8000/ingest/run
# Copy job_id mới
```
```bash
curl -s http://localhost:8000/jobs/<job_id_2> | python3 -m json.tool
# Mong đợi: docs_skipped = 1, docs_processed = 0 (hash trùng → không embed lại)
```

**6.3 — Sửa nội dung → phải UPDATE (thay vector):**
```bash
echo "Đã sửa nội dung sang phiên bản 2 hoàn toàn khác." > data/inbox/demo_incremental.txt
curl -s -X POST http://localhost:8000/ingest/run
# Copy job_id mới
```
```bash
curl -s http://localhost:8000/jobs/<job_id_3> | python3 -m json.tool
# Mong đợi: docs_updated = 1. Vector cũ đã bị xóa, vector mới đã được tạo.
```

**6.4 — (Tùy chọn) Xem payload version trong Qdrant:**
```bash
curl -s -X POST http://localhost:6333/collections/documents/points/scroll \
  -H 'Content-Type: application/json' \
  -d '{"limit":1,"with_payload":true,"with_vector":false,
       "filter":{"must":[{"key":"source_file","match":{"value":"demo_incremental.txt"}}]}}' \
  | python3 -m json.tool
```

**6.5 — (Tùy chọn) Chạy script E2E kiểm thử toàn bộ 3 kịch bản trên tự động:**
```bash
bash scripts/test_incremental_e2e.sh
```

---

### Bước 7: Phục hồi lỗi (Retry System — Sprint 6)

> **🎯 Đang demo tính năng:** Khi job thất bại (ví dụ mất kết nối AI), API cho phép tạo lại job retry an toàn mà không cần nạp lại từ đầu. Lịch sử job cũ vẫn được bảo toàn (Immutable Logs).

**👉 Cách nhanh nhất — Script tự động (khuyên dùng):**
```bash
bash scripts/test_retry.sh
```
*Script sẽ tự động: tắt Ollama → ingest → chờ FAILED → bật lại Ollama → gọi retry → chờ SUCCEEDED → xác minh lịch sử. In đầy đủ lệnh curl, raw JSON response, kỳ vọng vs thực tế và giải thích từng bước.*

> 💡 **Điểm hay của Script này:** Kể cả khi lỡ tay bấm `Ctrl+C` để thoát ngang script, nó vẫn có một cơ chế "bảo hiểm" (`trap EXIT`) đảm bảo Ollama sẽ **luôn luôn được tự động bật lại** để không làm hỏng hay treo các bài test phía sau của hệ thống.

**Cách thủ công (để quan sát từng bước):**

**7.1 — Làm sập Ollama để giả lập lỗi kết nối:**
```bash
docker compose stop ollama
# Xóa collection để bắt buộc nạp lại (không bị skip do hash cached)
curl -X DELETE http://localhost:6333/collections/documents
```

**7.2 — Kích hoạt nạp tài liệu:**
```bash
curl -X POST http://localhost:8000/ingest/run
# Copy lại job_id
```

**7.3 — Chờ ~10 giây rồi kiểm tra trạng thái:**
```bash
curl -s http://localhost:8000/jobs/<job_id> | python3 -m json.tool
# Mong đợi: "status": "failed", docs_failed = số file trong inbox
```

**7.4 — Khôi phục Ollama:**
```bash
docker compose start ollama
# Chờ ~15 giây để Ollama khởi động và load model xong
curl http://localhost:8000/ready    # Chờ đến khi trả về "ready": true
```

**7.5 — Gọi API Retry:**
```bash
curl -X POST http://localhost:8000/jobs/<job_id>/retry
# Mong đợi: {"new_job_id": "retry-xxxxxxxx-<job_id>", "message": "Job retried and enqueued successfully."}
```

**7.6 — Theo dõi job retry mới:**
```bash
curl -s http://localhost:8000/jobs/<new_job_id> | python3 -m json.tool
# Mong đợi: "status": "succeeded", docs_processed = số file trong inbox
```

**7.7 — Xác minh Immutable Logs (cả 2 job vẫn tồn tại):**
```bash
curl -s 'http://localhost:8000/jobs?status=failed' | python3 -m json.tool
# Job cũ vẫn ở status "failed" — không bị xóa hay ghi đè khi retry

curl -s 'http://localhost:8000/jobs?status=succeeded' | python3 -m json.tool
# Job retry mới với prefix "retry-" hiện status "succeeded"
```

---


### Bước 8: Quản lý & Lọc danh sách Job (Jobs API — Sprint 2, task 2.3.2)

> **🎯 Đang demo tính năng:** API liệt kê tác vụ có phân trang (`limit`/`offset`) và lọc theo trạng thái (`status`). Lúc này đã có đủ nhiều job từ các bước trên để filter thấy rõ sự khác biệt.

```bash
# Liệt kê 5 job gần nhất
curl -s 'http://localhost:8000/jobs?limit=5&offset=0' | python3 -m json.tool
# Mong đợi: total_count, items[], limit, offset

# Lọc chỉ lấy job thành công
curl -s 'http://localhost:8000/jobs?status=succeeded&limit=5' | python3 -m json.tool

# Lọc chỉ lấy job thất bại
curl -s 'http://localhost:8000/jobs?status=failed' | python3 -m json.tool
```

---

### Bước 9: Giám sát Worker qua Flower (Celery Monitoring — Sprint 2, task 2.7b)

> **🎯 Đang demo tính năng:** Bảng điều khiển **Flower** hiển thị số worker đang hoạt động, hàng đợi task, lịch sử task (succeeded/failed) và **traceback** chi tiết khi task lỗi.

**9.0 — Đảm bảo Flower đang chạy và mở dashboard:**
```bash
docker compose up -d flower
docker compose ps flower    # Trạng thái phải là "Up"
```
Mở trình duyệt: **http://localhost:5555**
Đăng nhập: **admin / admin123** (theo biến `FLOWER_BASIC_AUTH`).

---

#### Case 1: Nạp thành công → Thấy SUCCESS → Nạp lại → Thấy SUCCESS nhưng Skip

*Chứng minh hệ thống chạy tốt trong điều kiện bình thường, và tính năng khử trùng lặp hoạt động đúng.*

**Đảm bảo:** Qdrant và Ollama đang bật. Có file trong `data/inbox/`.

```bash
# Xóa collection để bắt đầu từ trạng thái sạch
curl -X DELETE http://localhost:6333/collections/documents

# Nạp lần 1
curl -X POST http://localhost:8000/ingest/run
```

**Quan sát trên Flower:**
- Tất cả task cha `ingest_task` và các task con `ingest_file_subtask` hiện màu **XANH (SUCCESS)**.
- Click vào task con bất kỳ → Tab **Result** → thấy `{"status": "ok", "chunks": N}`.

**Quan sát trên API:**
```bash
curl -s http://localhost:8000/jobs/<job_id> | python3 -m json.tool
# Mong đợi: "status": "succeeded", docs_processed = số file
```

---

Tiếp tục **nạp lại y nguyên** (không sửa file, không xóa DB):
```bash
curl -X POST http://localhost:8000/ingest/run
```

**Quan sát trên Flower:**
- Tất cả task vẫn màu **XANH (SUCCESS)** — nhưng lần này khác về nội dung Result.
- Click vào task con → Tab **Result** → thấy `{"status": "skipped"}`.

**Quan sát trên API:**
```bash
curl -s http://localhost:8000/jobs/<job_id_2> | python3 -m json.tool
# Mong đợi: "status": "succeeded", docs_processed = 0, docs_skipped = số file
```
*Hệ thống đã phát hiện nội dung trùng khớp hoàn toàn → bỏ qua bước embed → tiết kiệm 100% tài nguyên tính toán.*

---

#### Case 2: Lỗi nghiệp vụ — Tắt Ollama (Flower hiện XANH / SUCCESS nhưng Result báo lỗi)

*Task con tự xử lý lỗi cục bộ (Graceful Error). Luồng công việc không bị gián đoạn, callback vẫn tổng hợp được kết quả.*

```bash
# Xóa collection để buộc hệ thống phải nạp lại (không bị skip)
curl -X DELETE http://localhost:6333/collections/documents

# Tắt Ollama để giả lập mất kết nối AI
docker compose stop ollama

# Bấm nạp tài liệu
curl -X POST http://localhost:8000/ingest/run
```

**Quan sát trên Flower:**
- Các task con `ingest_file_subtask` vẫn báo màu **XANH (SUCCESS)** — vì tiến trình Python không bị crash.
- Click vào task con bất kỳ → Tab **Result** → thấy lỗi được trả về duyên dáng:
  `{"status": "failed", "error": "Ollama embedding failed: <urlopen error [Errno -2]...>"}`
- Task callback `finalize_ingest_job` cũng màu **XANH** → tổng hợp được đầy đủ kết quả lỗi.

**Quan sát trên API:**
```bash
curl -s http://localhost:8000/jobs/<job_id> | python3 -m json.tool
# Mong đợi: "status": "failed", docs_failed = số file
```

```bash
# Bật lại Ollama để tiếp tục các kịch bản sau
docker compose start ollama
```

---

#### Case 3: Lỗi hệ thống nghiêm trọng — Tắt Qdrant (Flower hiện ĐỎ / FAILURE)

*Khi hạ tầng cốt lõi sập, task cha ném lỗi thẳng ra ngoài (System Crash). Flower cảnh báo màu đỏ ngay lập tức.*

```bash
# Đảm bảo Ollama đang bật để không bị nhiễu lỗi khác
docker compose start ollama

# Tắt Qdrant để giả lập Database sập
docker compose stop qdrant

# Bấm nạp tài liệu
curl -X POST http://localhost:8000/ingest/run
```

**Quan sát trên Flower:**
- Task cha `ingest_task` lập tức hiện màu **ĐỎ (FAILURE)**.
- Click vào task cha đó → Tab **Traceback** → xem chi tiết vết lỗi hệ thống (Connection Error tới Qdrant).
- Các task con `ingest_file_subtask` **không được tạo ra** vì Master Task đã fail từ trước khi fan-out.

**Quan sát trên API:**
```bash
curl -s http://localhost:8000/jobs/<job_id> | python3 -m json.tool
# Mong đợi: "status": "failed", error_message chứa thông tin lỗi kết nối Qdrant
```

```bash
# Bật lại Qdrant để khôi phục hệ thống
docker compose start qdrant
```

---

## 4. Kiểm Thử Độ Bền (Hardening E2E Test Suite)

> **Phần này dành cho ai?** Dành cho Giám khảo muốn kiểm tra các tính năng **cấp hệ thống** nằm sâu trong kiến trúc, **không xuất hiện trực tiếp trong kịch bản demo bình thường** ở các Bước 1-9. Đây là bộ test chứng minh hệ thống hoạt động đúng kể cả ở các điều kiện biên và tình huống phi thường.

**Chạy toàn bộ 4 kịch bản chỉ bằng 1 lệnh:**
```bash
bash scripts/test_hardening_e2e.sh
```

> 💡 **Lưu ý thứ tự:** Script này phải chạy **sau** khi hệ thống đã `docker compose up` đầy đủ. Vì nó sẽ tắt/bật Ollama nên hãy đảm bảo không có bài demo tay nào đang chạy song song.

---

#### Hardening Test 1: Fail-Fast Config Validation

> **So sánh với Demo Bước 1-9:** Các bước đó đều test trên hệ thống đang chạy đúng. Test này giả lập một **Sysadmin cài sai biến môi trường** và kiểm tra hệ thống có từ chối khởi động hay không.

**Kịch bản:** Đặt `CHUNK_SIZE=100` nhưng `CHUNK_OVERLAP=200` (overlap > size — vô lý về mặt toán học).

**Kỳ vọng:** Container phải báo lỗi `ValueError: chunk_overlap must be strictly less than chunk_size` và từ chối khởi động ngay tức thì, không im lặng chạy với cấu hình lỗi.

**Ý nghĩa:** Đây là nguyên tắc **Fail-Fast** — phát hiện cấu hình sai càng sớm càng tốt, thay vì để lỗi âm ỉ và sinh ra dữ liệu chunk lỗi trong database mà không ai hay biết.

---

#### Hardening Test 2: Qdrant Payload Indexing (Auto Migration)

> **So sánh với Demo Bước 3 (Dry-run) / Bước 4 (Ingest):** Các bước đó test luồng dữ liệu. Test này kiểm tra **tối ưu hiệu năng bên trong Qdrant** — thứ Giám khảo không nhìn thấy bằng mắt thường.

**Kịch bản:** Nạp 1 file vào Qdrant trống, sau đó truy vấn trực tiếp Qdrant API xem schema database.

**Kỳ vọng:** Code phải tự động tạo ra `payload_schema` với 3 index: `doc_id`, `content_hash`, `source_file`.

**Ý nghĩa:** Không có index, mỗi lần kiểm tra trùng lặp (dedup) hệ thống phải quét toàn bộ kho vector — chậm như `O(n)`. Có index thì tìm kiếm nhanh như tra từ điển — `O(log n)`. Đây là việc database tự động migrate khi khởi động lần đầu.

---

#### Hardening Test 3: Log Context UUID Tracking

> **So sánh với Demo Bước 8 (Jobs API):** Bước 8 nhìn từ phía API (Client side). Test này nhìn từ **phía Server — Worker log** — thứ mà Devops/SRE dùng để dò tìm bug.

**Kịch bản:** Sau khi Job từ Test 2 hoàn thành, truy vấn thẳng log của Docker container `fpt-worker` và tìm kiếm các dòng có gắn UUID của Job đó.

**Kỳ vọng:** Phải tìm thấy ít nhất 1 dòng log dạng `[job_id: xxxx-xxxx] INFO Task succeeded in 0.002s`.

**Ý nghĩa:** Trong hệ thống chạy nhiều Job song song, nếu log không có UUID thì khi có lỗi sẽ không biết dòng log nào thuộc về Job nào. Kỹ thuật này gọi là **Structured Logging / Correlation ID** — tiêu chuẩn của hệ thống phân tán cấp doanh nghiệp.

---

#### Hardening Test 4: Tenacity Auto-Recovery (Chập chờn mạng ngắn hạn)

> **So sánh với Demo Bước 7 (Retry API):** Đây là điểm khác biệt quan trọng nhất!
>
> | | Bước 7 (Demo) | Test 4 (Hardening) |
> |---|---|---|
> | **Ollama tắt bao lâu?** | Lâu (> 1 phút), đủ để Job báo `failed` | Ngắn (15 giây), Job vẫn đang chờ |
> | **Job cuối cùng là gì?** | Mã job mới `retry-xxxx-...` | Cùng mã job ban đầu |
> | **Ai xử lý?** | Con người gọi API `/retry` | Thư viện Tenacity tự xử lý ngầm |
> | **Mục đích chứng minh?** | Cơ chế phục hồi cấp hệ thống | Khả năng tự phục hồi cấp mạng |

**Kịch bản:** Tắt Ollama → Bắn Job → Chờ 15s (Tenacity đang retry ngầm, in log `Retrying...`) → Bật Ollama lại → Chờ Job tự hoàn thành.

**Kỳ vọng:** Job vẫn báo `succeeded` với cùng `job_id` ban đầu — không cần gọi API retry, không cần tạo job mới.

**Ý nghĩa:** Hệ thống phân biệt rõ **2 tầng lỗi**: lỗi chớp nhoáng (mạng chập chờn 15s) thì tự xử lý im lặng; lỗi kéo dài (server sập 1 tiếng) mới leo thang lên cấp Retry API. Đây là kiến trúc **Defense in Depth** — có lớp trong lớp ngoài.

---

## 5. Hướng Dẫn Kiểm Thử Đơn Vị (Unit Testing)

Hệ thống được thiết kế cực kỳ dễ kiểm thử (Testability). Chạy bộ test giả lập (Mocking) không cần kết nối mạng bằng 2 cách:

**Cách 1: Chạy trực tiếp qua Docker (Khuyên dùng — Không cần setup môi trường máy thật):**
```bash
docker compose run --rm -v $(pwd)/tests:/app/tests api pytest tests/ -v
```

**Cách 2: Chạy Local (Yêu cầu đã kích hoạt Virtual Environment):**
```bash
# 1. Kích hoạt môi trường venv
source venv/bin/activate

# 2. Chạy pytest với PYTHONPATH
PYTHONPATH=src pytest tests/ -v
```

Toàn bộ logic từ Parser, OCR, Job Store, Lock đều được test độc lập với Mocking (đảm bảo độ phủ mã nguồn cao, an toàn tuyệt đối).

### Kiểm thử RAG Guardrail & Service
Hệ thống RAG được cô lập hoàn toàn nhờ công cụ `pytest-mock` và cấu trúc `pytest-asyncio`, giúp chạy trên môi trường Linux/WSL mà không cần bật LLM hay Qdrant:
```bash
# Kiểm thử logic cắt tỉa token và RAG Pipeline
pytest tests/test_rag_service.py -v

# Kiểm thử các trường hợp của Confidence Guardrail (Low score, Normal flow, Boundary)
pytest tests/test_rag_guardrail.py -v
```

---

## 5. Limitations & Next Steps (Hạn chế & Bước tiếp theo)

### Hạn chế hiện tại (Limitations)
* **Đã có Tìm kiếm (Search), CHƯA có Hỏi đáp (RAG):** API `/search` (dense retrieval — tìm chunk gần nghĩa từ Qdrant, trả kèm citation) **đã hoàn thành** (xem Bước 5). Tuy nhiên **chưa có `/rag/ask`** — hệ thống mới trả về các đoạn liên quan chứ **chưa dùng LLM sinh câu trả lời** hoàn chỉnh từ ngữ cảnh.
* **`/search` chưa chặn cứng `top_k` tối đa:** hiện chưa giới hạn `top_k ≤ 20` (query rỗng trả HTTP 422 do validation, thay vì 400); kho rỗng trả `[]` nhưng chưa kèm message gợi ý "hãy ingest".

### Bước tiếp theo (Next Steps)
1. **Sprint tiếp theo (RAG & Rerank):**
   * Xây dựng `/rag/ask` — ghép các chunk mà `/search` tìm được thành ngữ cảnh, đưa cho Ollama sinh câu trả lời kèm trích dẫn.
   * **Cài đặt Celery Rerank Task:** Thêm một task chạy ngầm chuyên biệt sử dụng mô hình Cross-Encoder (như `BGE-Reranker`) để xếp hạng lại mức độ liên quan của các chunks tìm thấy từ Qdrant DB, đảm bảo đưa những đoạn ngữ cảnh chuẩn xác nhất cho AI trả lời.
2. **Nâng cấp Tìm kiếm Lai (Hybrid Search):**
   * Cấu hình thêm mô hình Sparse Vector (BM25/Sparse Embeddings) trong Qdrant để kết hợp ưu điểm của cả **tìm kiếm từ khóa chính xác** và **tìm kiếm ngữ nghĩa vector**.
   * Sử dụng thuật toán RRF (Reciprocal Rank Fusion) để ghép điểm số của hai phương pháp trước khi đưa vào bước Rerank.
3. **Bảo mật:** Bổ sung API Key cho các endpoint nhạy cảm để tránh truy cập trái phép.
4. **Giao diện (UI):** Tích hợp giao diện Chat trực quan (như Open WebUI hoặc Custom SPA) để người dùng cuối dễ dàng tải file và trò chuyện thay vì dùng lệnh Terminal.
