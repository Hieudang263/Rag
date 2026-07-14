# Walkthrough: Comprehensive Modifications Summary

Tài liệu này tóm tắt toàn bộ các bước nâng cấp và sửa lỗi đã thực hiện trên dự án để hoàn thiện hệ thống nạp tài liệu phân tán (Distributed Ingestion Pipeline), sửa lỗi bộ test và tối ưu hóa trải nghiệm chạy thử.

---

## I. Distributed Architecture & Worker Hardening (Redis & Celery)

Nhằm đảm bảo hệ thống chịu lỗi tốt, không mất dữ liệu hàng đợi và tránh tình trạng race-condition khi nhiều worker chạy đồng thời, các thành phần sau đã được nâng cấp:

### 1. Redis Persistence (AOF)
* **File ảnh hưởng:** [docker-compose.yml](file:///u:/home/hieudang2603/bach%20khoa/FPT%20wsl/docker-compose.yml)
* **Chi tiết:** Kích hoạt chế độ ghi nhật ký Append-Only File bằng cách thêm cấu hình `redis-server --appendonly yes` và gắn volume lưu trữ `redis_data:/data`. Điều này đảm bảo khi cụm Redis bị sập đột ngột, toàn bộ trạng thái hàng đợi và danh sách Job không bị biến mất.

### 2. Thiết kế Cơ chế Khóa Thư mục (Folder Locking)
* **File ảnh hưởng:** [job_store.py](file:///u:/home/hieudang2603/bach%20khoa/FPT%20wsl/src/app/core/job_store.py)
* **Chi tiết:**
  - Xây dựng hàm `acquire_folder_lock` sử dụng lệnh `SET key value NX EX` trên Redis để khóa thư mục `data/inbox` dựa trên mã băm SHA256 đường dẫn thư mục.
  - Xây dựng hàm `release_folder_lock` bằng **Lua Script (Compare-and-Delete)** chạy nguyên tử (atomic), đảm bảo worker giải phóng khóa an toàn và tuyệt đối không xóa nhầm khóa của worker khác khi có hiện tượng timeout/chạy đè.

### 3. API & Celery Broker Safety
* **File ảnh hưởng:**
  - [ingest.py (routes)](file:///u:/home/hieudang2603/bach%20khoa/FPT%20wsl/src/app/api/routes/ingest.py)
  - [celery_app.py](file:///u:/home/hieudang2603/bach%20khoa/FPT%20wsl/src/app/core/celery_app.py)
* **Chi tiết:**
  - Tích hợp kiểm tra khóa thư mục trực tiếp tại endpoint `/ingest/run`. Nếu phát hiện thư mục đang bị lock bởi job khác, API lập tức phản hồi mã lỗi `409 Conflict`.
  - Cấu hình `visibility_timeout = 3600` giây cho Celery Broker (Redis) để tránh việc hàng đợi tự động phân phối lại một task lớn đang xử lý dở dang cho worker khác.

### 4. API Tác vụ & Giám sát (Job Monitoring & Retry)
* **File ảnh hưởng:** [jobs.py](file:///u:/home/hieudang2603/bach%20khoa/FPT%20wsl/src/app/api/routes/jobs.py)
* **Chi tiết:**
  - **Sửa lỗi sập API nghiêm trọng (`Internal Server Error 500 - WRONGTYPE`):** Trước đây, route `/jobs/{id}` gọi qua `job_manager.py` dùng lệnh `GET` (dạng String) của Redis, trong khi Worker lại lưu kết quả bằng `HSET` (dạng Hash). Điều này gây crash Redis ngay lập tức. Để sửa lỗi, chúng tôi đã **xóa hoàn toàn file `job_manager.py`** và chuyển sang dùng `job_store.py` (đồng bộ cấu trúc Hash với Worker).
  - **Cải tiến cấu trúc API (So sánh Trước và Sau):**
    * **Quản lý trạng thái (State Management):**
      - *Trước đây:* Dùng `JobManager` lưu dữ liệu tạm thời qua Dependency Injection. Dữ liệu mất sạch khi API restart.
      - *Hiện tại:* Dùng trực tiếp `job_store` (kết nối Redis) dạng Singleton. Trạng thái Job được lưu trữ bền vững, không bị xung đột kiểu dữ liệu.
    * **Đồng bộ hóa tác vụ Celery:**
      - *Trước đây:* Gọi task qua tên ngắn `app.tasks.ingest_task` truyền tham số dạng list (`args=[...]`).
      - *Hiện tại:* Gọi chuẩn namespace đầy đủ `app.tasks.ingest.ingest_task` và truyền `kwargs` chứa cấu hình `folder_path` phục vụ khóa thư mục.
    * **Xử lý dữ liệu (Data Mapping):** Gom về hàm dùng chung `map_job_info` giúp bóc tách ISO datetime chuẩn hóa dữ liệu đầu ra đồng nhất và sạch sẽ hơn.

### 5. Khắc phục Lỗi Broken Pipe khi nạp file lớn
* **File ảnh hưởng:** [tasks/ingest.py](file:///u:/home/hieudang2603/bach%20khoa/FPT%20wsl/src/app/tasks/ingest.py)
* **Chi tiết:**
  - Loại bỏ lệnh debug `time.sleep(10)` dư thừa làm chậm luồng xử lý.
  - Sửa lỗi sập kết nối khi đẩy khối lượng lớn dữ liệu vector lên cơ sở dữ liệu bằng cách chia nhỏ quá trình đẩy vector (upsert) thành từng cụm nhỏ (Batch size = 50).

---

## II. Tương thích Môi trường & Sửa lỗi Bộ Test tự động (Pytest)

Khắc phục triệt để tình trạng lỗi tương thích môi trường local và lỗi kết nối, đưa tỷ lệ test pass lên **43/43 (100%)**:

### 1. Sửa lỗi tương thích Python 3.10 (ImportError Crash)
* **File ảnh hưởng:** Các file hệ thống (`job.py`, `job_store.py`, v.v.)
* **Chi tiết:** Môi trường Docker chạy Python 3.11 hỗ trợ `from datetime import UTC`, nhưng máy local (WSL) của bạn đang chạy Python 3.10 sẽ bị crash lập tức. Đã đổi toàn bộ sang `from datetime import timezone` và dùng `timezone.utc` để đảm bảo code chạy trơn tru trên mọi môi trường.

### 2. Viết bộ giả lập (Mock) Lua Script cho fakeredis
* **File ảnh hưởng:** Tạo mới [test_job_store.py](file:///u:/home/hieudang2603/bach%20khoa/FPT%20wsl/tests/test_job_store.py)
* **Chi tiết:** Thư viện giả lập `fakeredis` không hỗ trợ thực thi cú pháp Lua (`eval`) gây lỗi crash test. Đã viết bộ Mock chèn code Python giả lập hành vi giải phóng lock của Lua script, giúp test cơ chế khóa Folder Lock offline mượt mà.

### 3. Nâng cấp toàn diện Test API & Dọn dẹp Code cũ
* **File ảnh hưởng:** Xóa `tests/test_job_manager.py`, Viết lại [test_api_jobs.py](file:///u:/home/hieudang2603/bach%20khoa/FPT%20wsl/tests/test_api_jobs.py)
* **Chi tiết:** Xóa bỏ bộ test cũ không còn giá trị (`test_job_manager.py`). Viết lại hoàn toàn `test_api_jobs.py` dùng Mock định vị chính xác đường dẫn module `celery_app`, giúp test API siêu tốc không cần Redis thật. Thay thế class `JobManager` bằng `JobStore` trong file test thủ công.

---

## III. Tối ưu hóa Script E2E & Hệ thống Tài liệu (Docs)

* **File ảnh hưởng:** [test_e2e_async.sh](file:///u:/home/hieudang2603/bach%20khoa/FPT%20wsl/scripts/test_e2e_async.sh) và bổ sung tài liệu [testing.md](file:///u:/home/hieudang2603/bach%20khoa/FPT%20wsl/docs/testing.md)
* **Chi tiết:**
  - **Bổ sung tài liệu Test:** Tạo file hướng dẫn kiểm thử bài bản (`docs/testing.md`) chỉ rõ cách test OCR, cách chạy script tự động và phân biệt các loại test.
  - **Quản lý dữ liệu thông minh:** Script chỉ tự động tạo file test dummy khi thư mục `data/inbox/` rỗng. Nếu có sẵn file, script sẽ nạp luôn file đó.
  - **Bóc tách JSON vững chắc:** Dùng Python nhúng trực tiếp vào Bash để đọc JSON thay vì dùng `grep` thô sơ, triệt tiêu lỗi vỡ chuỗi Regex.
  - **Xuất báo cáo JSON định dạng đẹp:** Khi job kết thúc, script gọi `python3 -m json.tool` để in thông tin Job dưới dạng JSON thụt lề rõ ràng.
  - **Quốc tế hóa & UI:** Dịch thông báo sang tiếng Anh, bổ sung màu ANSI và biểu tượng (🚀, 🎉, ✨).

---

## IV. Tinh chỉnh Bộ đọc chữ trên ảnh (OCR)

* **File ảnh hưởng:** [.env](file:///u:/home/hieudang2603/bach%20khoa/FPT%20wsl/.env)
* **Chi tiết:**
  - Đổi cấu hình Tesseract sang `OCR_PSM=6` (coi ảnh là một khối text duy nhất) và kích hoạt chế độ nhị phân hóa ảnh `OCR_BINARIZE=true`.
  - Giúp cải thiện đáng kể độ chính xác khi quét các ký tự tiếng Việt có dấu và loại bỏ sạch ký tự rác từ các tấm ảnh chụp không đủ sáng bằng điện thoại (ví dụ: `iOS.jpg`).
