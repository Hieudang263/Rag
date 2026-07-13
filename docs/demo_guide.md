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

Dưới đây là kịch bản chạy demo thực tế từ lúc khởi động cho tới khi theo dõi tiến trình. Khách hàng/PO có thể trực tiếp quan sát.

### Bước 1: Khởi động & Kiểm tra sức khỏe (Sprint 1 & Sprint 5)
Hệ thống tuân thủ nguyên tắc "One command up" (Chỉ 1 lệnh là chạy toàn bộ).
```bash
docker compose up --build -d
```

#### A. Kiểm tra trạng thái sẵn sàng qua API Gateway (FastAPI)
Kiểm tra xem các dịch vụ vệ tinh đã thực sự sẵn sàng phục vụ người dùng chưa:
* **Kiểm tra Readiness (Kiểm tra Qdrant, Ollama và AI Model đã sẵn sàng chưa - Timeout 3s):**
  ```bash
  curl http://localhost:8000/ready
  ```
* **Kiểm tra chi tiết & đo độ trễ (Latency) tới Qdrant và Ollama - Timeout 5s:**
  ```bash
  curl http://localhost:8000/health/detailed
  ```

#### B. Kiểm tra sức khỏe từng dịch vụ riêng lẻ (Chẩn đoán thủ công)
Để kiểm tra độ ổn định của riêng từng thành phần trong Stack:
* **Kiểm tra cơ sở dữ liệu Vector Qdrant:**
  ```bash
  curl http://localhost:6333/healthz
  ```
* **Kiểm tra dịch vụ AI Ollama:** (Vì cổng `11434` của Ollama không map trực tiếp ra ngoài máy Host để bảo mật, ta kiểm tra trực tiếp qua CLI của Ollama trong container)
  ```bash
  docker exec fpt-ollama ollama list
  ```
  *Phản hồi mong đợi: Danh sách các model đã tải (cần thấy `llama3.2:latest` hoặc model tương đương).*
* **Kiểm tra Middleware Redis:** (Do Redis sử dụng giao thức TCP riêng biệt, ta ping trực tiếp vào container)
  ```bash
  docker exec fpt-redis redis-cli ping
  # Phản hồi mong đợi: PONG
  ```
* **Kiểm tra Celery Worker:** (Đảm bảo Worker đang lắng nghe hàng đợi tác vụ)
  ```bash
  docker exec fpt-worker celery -A app.core.celery_app status
  ```

### Bước 2: Xem trước nội dung (Smart Parser & OCR)
Đưa các loại tài liệu (PDF thường, ảnh hóa đơn, file Word, bảng biểu CSV) vào thư mục `data/inbox/`. Gọi các lệnh sau để xem khả năng bóc tách siêu việt (có tự động chạy OCR cho ảnh):

* **Xem danh sách toàn bộ các file đã sẵn sàng để bóc tách:**
  ```bash
  curl -s http://localhost:8000/ingest/preview
  ```
* **Xem trước nội dung trích xuất chi tiết của một file cụ thể (ví dụ file CSV):**
  ```bash
  curl -s 'http://localhost:8000/ingest/preview?source=test_rules.csv'
  ```
* **Xem trước nội dung trích xuất của file PDF Scan (sẽ kích hoạt mô hình OCR ngầm):**
  ```bash
  curl -s 'http://localhost:8000/ingest/preview?source=VNG_D2_TTNT_HK253_2026-06-17.pdf.pdf.pdf'
  ```
* **Xem trước nội dung trích xuất từ hình ảnh chụp có chứa chữ (OCR):**
  ```bash
  curl -s 'http://localhost:8000/ingest/preview?source=20211124_134735260_iOS.jpg'
  ```
* **Test hiện tượng "Ảo giác OCR" (Khi nạp ảnh chân dung, không phải tài liệu):**
  > ⚠️ **Chú ý:** Mô hình OCR chuyên đọc tài liệu. Nếu cố tình đẩy ảnh chụp người hoặc phong cảnh vào, AI sẽ "ảo giác" và nhận diện nếp nhăn áo hoặc các chi tiết nền thành những ký tự rác.
  ```bash
  curl -s 'http://localhost:8000/ingest/preview?source=z4698628008160_404f0a405ae01814bc4a830897bc13c0.jpg'
  ```

### Bước 3: Chạy Kịch bản Tự động (Auto-Polling E2E)
Thay vì bấm lệnh bằng tay mòn mỏi, hệ thống cung cấp một Script Tự động hóa chuẩn E2E (End-to-End). Kịch bản này sẽ:
1. Tự gọi API `POST /ingest/run` kích hoạt hệ thống ngầm.
2. Tự động lấy `job_id`.
3. Tự động quét vòng lặp `GET /jobs/{job_id}` mỗi 2 giây để báo cáo tiến độ.

**👉 Lệnh Demo ăn tiền nhất:**
```bash
bash scripts/test_e2e_async.sh
```
*(Màn hình sẽ hiển thị tiến độ chạy ngầm và chốt lại bằng dòng chữ xanh `[PASS]` cực kỳ trực quan).*

### Bước 4: Demo Khóa Thư Mục (Folder Lock - Sprint 6)
Để chứng minh hệ thống không bị lỗi quá tải khi 2 người cùng bấm nút "Nạp tài liệu":
1. Bắn lệnh: `curl -X POST http://localhost:8000/ingest/run`
2. **Ngay lập tức** gõ lại lệnh trên.
3. *Kết quả:* Lần 2 bị từ chối ngay lập tức với mã lỗi `409 Conflict: A job is already running`.

### Bước 5: Phục hồi lỗi (Retry System - Sprint 6)
Hệ thống cho phép phục hồi (retry) một Job bị thất bại (ví dụ: do mất kết nối với mô hình AI hoặc Database). Dưới đây là kịch bản kiểm thử End-to-End thực tế để ép lỗi và gọi phục hồi:

1. **Làm sập dịch vụ Ollama** để giả lập lỗi kết nối:
   ```bash
   docker compose stop ollama
   ```
2. **Kích hoạt nạp dữ liệu (Ingest):** (Đảm bảo có file trong `data/inbox/`)
   ```bash
   curl -X POST http://localhost:8000/ingest/run
   ```
   *(Nhớ copy lại `job_id` trả về).*
3. **Kiểm tra trạng thái thất bại:** Chờ khoảng 10 giây và gọi API kiểm tra:
   ```bash
   curl http://localhost:8000/jobs/<job_id>
   ```
   *Kết quả trạng thái sẽ là `"failed"` kèm thông báo lỗi kết nối vì Celery Worker không gọi được Ollama.*
4. **Khôi phục dịch vụ Ollama:**
   ```bash
   docker compose start ollama
   ```
   *(Chờ 5 giây để Ollama khởi động sẵn sàng).*
5. **Gọi API Retry** để sửa lỗi an toàn:
   ```bash
   curl -X POST http://localhost:8000/jobs/<job_id>/retry
   ```
   *Hệ thống sẽ trả về thông báo thành công kèm một ID tác vụ mới có tiền tố `retry-...`. Hãy dùng ID mới này để kiểm tra (bước 3), trạng thái sẽ là `"succeeded"`.*

### Bước 6: Tìm kiếm ngữ nghĩa (Vector Search — Sprint 2, task 2.7)

> **🎯 Đang demo tính năng:** Tìm kiếm **dense retrieval** — nhập một câu hỏi, hệ thống embed câu hỏi qua Ollama (cùng model đã index), tìm các đoạn (chunk) gần nghĩa nhất trong Qdrant và trả về **kèm trích dẫn** (source_file, score, excerpt).

**Điều kiện:** đã ingest ít nhất 1 tài liệu ở Bước 3.

1. **Tìm kiếm với một câu truy vấn** (đổi câu hỏi theo nội dung tài liệu bạn đã nạp):
   ```bash
   curl -s -G 'http://localhost:8000/search' \
     --data-urlencode 'q=công ty làm về lĩnh vực gì' \
     --data-urlencode 'top_k=3' | python3 -m json.tool
   ```
   *Kết quả mong đợi: một mảng JSON, sắp xếp **score giảm dần**, mỗi phần tử gồm `chunk_id`, `doc_id`, `source_file`, `score`, `excerpt` (trích đoạn ≤200 ký tự), `metadata`.*

   > ⚠️ **Bắt buộc dùng `-G --data-urlencode`** khi câu hỏi có **dấu cách hoặc tiếng Việt**. Nếu nhét thẳng vào URL (`?q=câu có dấu cách`), curl báo lỗi *URL bad format* và trả rỗng → `json.tool` in `Expecting value: line 1 column 1 (char 0)`.

2. **Chứng minh xử lý biên — kho rỗng trả mảng rỗng** (chạy khi collection chưa có vector):
   ```bash
   curl -s -G 'http://localhost:8000/search' --data-urlencode 'q=bất kỳ' | python3 -m json.tool
   ```
   *Kết quả mong đợi: `[]` (không lỗi 500).*

### Bước 7: Nạp thông minh — Chống trùng & Cập nhật (Incremental / Dedup — Sprint 2, task 2.4 + 2.5)

> **🎯 Đang demo tính năng:** Hệ thống nhận dạng file theo **nội dung (sha256)**, không theo tên. Nạp lại file **không đổi** → **bỏ qua** (skip); nạp file **đã sửa nội dung** → **xoá vector cũ, nạp lại** và **tăng version**. Không bao giờ tạo vector trùng.

**Cách nhanh (script tự động):**
```bash
bash scripts/test_incremental_e2e.sh
```

**Cách thủ công (để quan sát từng bước):**
1. **Tạo file & nạp lần đầu:**
   ```bash
   echo "Đây là tài liệu demo incremental, phiên bản 1." > data/inbox/demo_incremental.txt
   curl -s -X POST http://localhost:8000/ingest/run      # copy lại job_id
   ```
   ```bash
   curl -s http://localhost:8000/jobs/<job_id> | python3 -m json.tool
   ```
   *Kết quả mong đợi: `docs_processed` tăng 1.*

2. **Nạp LẠI y nguyên (không sửa gì) → phải SKIP:**
   ```bash
   curl -s -X POST http://localhost:8000/ingest/run      # copy job_id mới
   curl -s http://localhost:8000/jobs/<job_id_2> | python3 -m json.tool
   ```
   *Kết quả mong đợi: `docs_skipped` = 1, `docs_processed` = 0 (nội dung không đổi → không embed lại).*

3. **Sửa nội dung → phải UPDATE (thay vector, tăng version):**
   ```bash
   echo "Đã sửa nội dung sang phiên bản 2 hoàn toàn khác." > data/inbox/demo_incremental.txt
   curl -s -X POST http://localhost:8000/ingest/run      # copy job_id mới
   curl -s http://localhost:8000/jobs/<job_id_3> | python3 -m json.tool
   ```
   *Kết quả mong đợi: `docs_updated` = 1. Kiểm tra payload thấy `version` = 2, vector cũ đã bị thay bằng vector mới.*

4. **(Tuỳ chọn) Xem `version`/`content_hash` trong Qdrant của riêng file này:**
   ```bash
   curl -s -X POST http://localhost:6333/collections/documents/points/scroll \
     -H 'Content-Type: application/json' \
     -d '{"limit":1,"with_payload":true,"with_vector":false,
          "filter":{"must":[{"key":"source_file","match":{"value":"demo_incremental.txt"}}]}}' \
     | python3 -m json.tool
   ```

### Bước 8: Chạy thử không rủi ro (Dry-run Mode — Sprint 2, task 2.6)

> **🎯 Đang demo tính năng:** `dry_run=true` chạy **đủ** pipeline (đọc → chunk → embed thật) để **ước tính** số liệu, nhưng **KHÔNG** ghi vào Qdrant — dùng để xem trước "nếu ingest thì sẽ tạo/xoá bao nhiêu vector" mà không gây tác dụng phụ.

1. **Đếm số vector TRƯỚC khi dry-run:**
   ```bash
   curl -s -X POST http://localhost:6333/collections/documents/points/count \
     -H 'Content-Type: application/json' -d '{"exact":true}'
   ```
   *(Ghi nhớ con số `count`.)*

2. **Gọi dry-run:**
   ```bash
   curl -s -X POST 'http://localhost:8000/ingest/run?dry_run=true' | python3 -m json.tool
   ```
   *Kết quả mong đợi: JSON đủ **7 trường** — `estimated_chunks`, `files_new`, `files_skipped_duplicate`, `files_to_update`, `vectors_to_create`, `vectors_to_delete`, `dry_run: true`.*

3. **Đếm lại số vector SAU khi dry-run → phải KHÔNG đổi:**
   ```bash
   curl -s -X POST http://localhost:6333/collections/documents/points/count \
     -H 'Content-Type: application/json' -d '{"exact":true}'
   ```
   *Kết quả mong đợi: `count` **y hệt** bước 1 → chứng minh dry-run không có side-effect.*

### Bước 9: Quản lý & lọc danh sách Job (Jobs API — Sprint 2, task 2.3.2)

> **🎯 Đang demo tính năng:** API liệt kê tác vụ có **phân trang** (`limit`/`offset`) và **lọc theo trạng thái** (`status`).

1. **Liệt kê job gần nhất (phân trang):**
   ```bash
   curl -s 'http://localhost:8000/jobs?limit=5&offset=0' | python3 -m json.tool
   ```
   *Kết quả mong đợi: JSON gồm `total_count`, `items[]`, `limit`, `offset`.*

2. **Lọc theo trạng thái:**
   ```bash
   curl -s 'http://localhost:8000/jobs?status=succeeded&limit=5' | python3 -m json.tool
   curl -s 'http://localhost:8000/jobs?status=failed' | python3 -m json.tool
   ```
   *Kết quả mong đợi: chỉ trả các job đúng `status` yêu cầu.*

### Bước 10: Giám sát Worker & Kiểm thử nâng cao qua Flower (Celery Monitoring — Sprint 2, task 2.7b)

> **🎯 Đang demo tính năng:** Bảng điều khiển **Flower** hiển thị số worker đang hoạt động, hàng đợi task, lịch sử task (succeeded/failed/retried) và **traceback** khi task lỗi.

1. **Đảm bảo service Flower đang chạy:**
   ```bash
   docker compose up -d flower
   docker compose ps flower        # trạng thái phải là Up
   ```

2. **Mở dashboard trên trình duyệt:**
   ```
   http://localhost:5555
   ```
   *Đăng nhập bằng tài khoản mặc định (biến `FLOWER_BASIC_AUTH`): **admin / admin123**.*

3. **Kịch bản Kiểm thử & Giám sát Nâng cao (Phân biệt Loại Lỗi):**
   Để PO kiểm chứng tính toàn vẹn và cơ chế xử lý lỗi của hệ thống qua Flower, thực hiện theo thứ tự logic sau:

   #### A. Trường hợp nạp thành công & Khử trùng lặp (Normal Case & Deduplication)
   *Chứng minh hệ thống chạy thành công khi mọi thứ hoạt động bình thường, và khả năng tự động bỏ qua các file trùng lặp để tiết kiệm tài nguyên.*

   - **Nạp lần 1 (Nạp thành công):** Đảm bảo cả Qdrant và Ollama đang bật. Bấm nạp tài liệu:
     ```bash
     curl -X POST http://localhost:8000/ingest/run
     ```
     *Kết quả trên API:* Trạng thái `"status": "succeeded"`, `"docs_processed": 6`.
     *Kết quả trên Flower:* Tất cả task cha và con hiện màu **XANH (SUCCESS)**.
   - **Nạp lần 2 (Khử trùng lặp):** Không thay đổi file, không xóa DB, tiếp tục bấm nạp tài liệu lần nữa:
     ```bash
     curl -X POST http://localhost:8000/ingest/run
     ```
     *Kết quả trên API:* Trạng thái vẫn là `"status": "succeeded"`, nhưng `"docs_processed": 0` và `"docs_skipped": 6`.
     *Ý nghĩa:* Hệ thống phát hiện nội dung file trùng khớp hoàn toàn nên tự động bỏ qua toàn bộ bước vector hóa, tiết kiệm 100% thời gian xử lý.

   #### B. Lỗi nghiệp vụ (Graceful Error - Flower hiện màu XANH / SUCCESS)
   *Được thiết kế cho các lỗi cục bộ khi xử lý nội dung (ví dụ: mất kết nối Ollama). Worker tự xử lý lỗi và báo cáo về API mà không làm sập luồng công việc.*

   - **Thực hiện:**
     - Xóa dữ liệu cũ trong Qdrant để bắt buộc hệ thống phải nạp lại (không bị skip):
       ```bash
       curl -X DELETE http://localhost:6333/collections/documents
       ```
     - Tắt Ollama để giả lập mất kết nối AI:
       ```bash
       docker compose stop ollama
       ```
     - Bấm nạp tài liệu:
       ```bash
       curl -X POST http://localhost:8000/ingest/run
       ```
   - **Quan sát trên Flower:**
     - Các task con `ingest_file_subtask` vẫn báo màu **XANH (SUCCESS)** vì tiến trình Python không bị crash đột ngột.
     - Click vào task con bất kỳ $\rightarrow$ Xem mục **Result**, bạn sẽ thấy thông tin lỗi được trả về duyên dáng: `{"status": "failed", "error": "Ollama embedding failed..."}`.
   - **Quan sát trên API:** API `GET /jobs/<job_id>` báo màu đỏ (FAILED) đúng thực tế do không nạp được vector.

   #### C. Lỗi hệ thống nghiêm trọng (System Crash - Flower hiện màu ĐỎ / FAILURE)
   *Áp dụng khi gặp sự cố nghiêm trọng về hạ tầng (ví dụ: Database Qdrant bị sập). Task cha (Master Task) sẽ ném lỗi thẳng ra ngoài để thông báo dừng toàn bộ hệ thống ngay lập tức.*

   - **Thực hiện:**
     - Bật lại Ollama để hệ thống không bị nhiễu lỗi AI:
       ```bash
       docker compose start ollama
       ```
     - Tắt Qdrant:
       ```bash
       docker compose stop qdrant
       ```
     - Bấm nạp tài liệu:
       ```bash
       curl -X POST http://localhost:8000/ingest/run
       ```
   - **Quan sát trên Flower:**
     - Task cha `ingest_task` lập tức hiện màu **ĐỎ (FAILURE)**.
     - Click vào task cha đó $\rightarrow$ Chọn tab **Traceback** để xem chi tiết vết lỗi hệ thống (Connection Error tới Qdrant).

---

## 4. Hướng Dẫn Kiểm Thử Tự Động (Unit Testing)
Hệ thống được thiết kế cực kỳ dễ test (Testability). Chạy bộ test giả lập (Mocking) không cần mở mạng:
```bash
source .venv/bin/activate
PYTHONPATH=src pytest tests/ -v
```
Toàn bộ logic từ Parser, OCR, Job Store, Lock đều được test độc lập (đảm bảo độ phủ mã nguồn cao).

---

## 5. Limitations & Next Steps (Hạn chế & Bước tiếp theo)

### Hạn chế hiện tại (Limitations)
* **Đã có Tìm kiếm (Search), CHƯA có Hỏi đáp (RAG):** API `/search` (dense retrieval — tìm chunk gần nghĩa từ Qdrant, trả kèm citation) **đã hoàn thành** (xem Bước 6). Tuy nhiên **chưa có `/rag/ask`** — hệ thống mới trả về các đoạn liên quan chứ **chưa dùng LLM sinh câu trả lời** hoàn chỉnh từ ngữ cảnh.
* **`/search` chưa chặn cứng `top_k` tối đa:** hiện chưa giới hạn `top_k ≤ 20` (query rỗng trả HTTP 422 do validation, thay vì 400); kho rỗng trả `[]` nhưng chưa kèm message gợi ý "hãy ingest".

### Bước tiếp theo (Next Steps)
1. **Sprint tiếp theo (RAG):** Xây dựng `/rag/ask` — ghép các chunk mà `/search` tìm được thành ngữ cảnh, đưa cho Ollama sinh câu trả lời kèm trích dẫn. Bổ sung cap `top_k ≤ 20` cho `/search`.
2. **Bảo mật:** Bổ sung API Key cho các endpoint nhạy cảm để tránh truy cập trái phép.
3. **Giao diện (UI):** Tích hợp giao diện Chat trực quan (như Open WebUI) để người dùng cuối dễ dàng tải file và trò chuyện thay vì dùng lệnh Terminal.
