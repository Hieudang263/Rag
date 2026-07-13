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

### Bước 6: Giám sát trạng thái & Kiểm thử nâng cao qua Flower (Celery Monitoring - Sprint 3)

Hệ thống tích hợp bảng điều khiển Flower (`http://localhost:5555`) để giám sát các worker chạy ngầm. Dưới đây là quy trình kiểm thử nâng cao theo thứ tự logic để PO kiểm chứng tính toàn vẹn và cơ chế xử lý lỗi của hệ thống:

#### A. Trường hợp nạp thành công & Khử trùng lặp (Normal Case & Deduplication)
*Chứng minh hệ thống chạy thành công khi mọi thứ hoạt động bình thường, và khả năng tự động bỏ qua các file trùng lặp để tiết kiệm tài nguyên.*

1. **Nạp lần 1 (Nạp thành công):** Đảm bảo cả Qdrant và Ollama đang bật. Bấm nạp tài liệu:
   ```bash
   curl -X POST http://localhost:8000/ingest/run
   ```
   *Kết quả trên API:* Trạng thái `"status": "succeeded"`, `"docs_processed": 6`.
   *Kết quả trên Flower:* Tất cả task cha và con hiện màu **XANH (SUCCESS)**.
2. **Nạp lần 2 (Khử trùng lặp):** Không thay đổi file, không xóa DB, tiếp tục bấm nạp tài liệu lần nữa:
   ```bash
   curl -X POST http://localhost:8000/ingest/run
   ```
   *Kết quả trên API:* Trạng thái vẫn là `"status": "succeeded"`, nhưng `"docs_processed": 0` và `"docs_skipped": 6`.
   *Ý nghĩa:* Hệ thống phát hiện nội dung file trùng khớp hoàn toàn nên tự động bỏ qua toàn bộ bước vector hóa, tiết kiệm 100% thời gian xử lý.

#### B. Lỗi nghiệp vụ (Graceful Error - Flower hiện màu XANH / SUCCESS)
*Được thiết kế cho các lỗi cục bộ khi xử lý nội dung (ví dụ: mất kết nối Ollama). Worker tự xử lý lỗi và báo cáo về API mà không làm sập luồng công việc.*

1. **Thực hiện:**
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
2. **Quan sát trên Flower:**
   - Các task con `ingest_file_subtask` vẫn báo màu **XANH (SUCCESS)** vì tiến trình Python không bị crash đột ngột.
   - Click vào task con bất kỳ $\rightarrow$ Xem mục **Result**, bạn sẽ thấy thông tin lỗi được trả về duyên dáng: `{"status": "failed", "error": "Ollama embedding failed..."}`.
3. **Quan sát trên API:** API `GET /jobs/<job_id>` báo màu đỏ (FAILED) đúng thực tế do không nạp được vector.

#### C. Lỗi hệ thống nghiêm trọng (System Crash - Flower hiện màu ĐỎ / FAILURE)
*Áp dụng khi gặp sự cố nghiêm trọng về hạ tầng (ví dụ: Database Qdrant bị sập). Task cha (Master Task) sẽ ném lỗi thẳng ra ngoài để thông báo dừng toàn bộ hệ thống ngay lập tức.*

1. **Thực hiện:**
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
2. **Quan sát trên Flower:**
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
* **Chưa hỗ trợ Hỏi đáp & Tìm kiếm (RAG/Retrieval):** Hệ thống phiên bản v0.1 mới chỉ tập trung hoàn thành Pipeline nạp tài liệu (Ingestion). Toàn bộ dữ liệu tài liệu đã được chuyển đổi thành vector và lưu trữ trong Qdrant DB, nhưng **chưa thể hỏi đáp trực tiếp** do các API `/search` và `/rag/ask` chưa được xây dựng ở phase này.

### Bước tiếp theo (Next Steps)
1. **Sprint 3 (Retrieval & RAG):** Xây dựng các API `/search` (tìm kiếm ngữ nghĩa tương đồng từ Qdrant) và `/rag/ask` (kết hợp prompt ngữ cảnh đưa cho Ollama để trả lời câu hỏi).
2. **Bảo mật:** Bổ sung API Key cho các endpoint nhạy cảm để tránh truy cập trái phép.
3. **Giao diện (UI):** Tích hợp giao diện Chat trực quan (như Open WebUI) để người dùng cuối dễ dàng tải file và trò chuyện thay vì dùng lệnh Terminal.
