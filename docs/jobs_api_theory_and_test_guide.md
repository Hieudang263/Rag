# Nguyên lý và Hướng dẫn Kiểm thử API Jobs (GET & POST)

Tài liệu này giải thích chi tiết nguyên lý hoạt động và kiến trúc kiểm thử của hai API quản lý tác vụ (Jobs API) vừa được xây dựng, đồng thời cung cấp hướng dẫn chạy test chi tiết trên môi trường Ubuntu/Linux.

---

## 1. Tổng quan về 2 API

Chúng ta vừa hoàn thiện 2 endpoint API quan trọng để tương tác với `JobManager` và `Celery`:

1. **`GET /jobs/{job_id}`**: Lấy thông tin chi tiết của một tác vụ đang hoặc đã chạy.
2. **`POST /jobs/{job_id}/retry`**: Thử lại (retry) một tác vụ đã bị thất bại (`FAILED`).

---

## 2. Nguyên lý Hoạt động (Theory)

### 2.1. API `GET /jobs/{job_id}`
- **Mục tiêu:** Trả về một đối tượng JSON chuẩn xác gồm **10 trường thông tin**: `job_id`, `status`, `created_at`, `started_at`, `finished_at`, `duration_seconds`, `docs_total`, `docs_processed`, `docs_failed`, `error_message`.
- **Nguyên lý:**
  - API sử dụng dependency injection của FastAPI (`Depends(get_job_manager)`) để lấy ra `JobManager`.
  - Tra cứu Redis để lấy dữ liệu Job. Nếu không tồn tại, văng lỗi `HTTP 404 Not Found`.
  - Nếu Job tồn tại, tính toán thời lượng chạy (duration) thông qua phép trừ `finished_at - started_at` (hoặc `datetime.now() - started_at` nếu job đang chạy).
  - Trích xuất an toàn các chỉ số `docs_*` từ cấu trúc từ điển `job.result` (do Celery Worker cập nhật khi hoàn thành).

### 2.2. API `POST /jobs/{job_id}/retry`
- **Mục tiêu:** Tái khởi động một công việc bị lỗi một cách an toàn mà không làm hỏng dữ liệu lịch sử.
- **Nguyên lý:**
  - Kiểm tra xem `job_id` cũ có đúng ở trạng thái `FAILED` hay không (để ngăn chặn việc retry các job đang chạy hoặc đã thành công). Trả về `HTTP 400 Bad Request` nếu vi phạm.
  - Sinh ra một **ID hoàn toàn mới** (kèm theo tiền tố `retry-` và nối với ID cũ) thay vì tái sử dụng ID cũ. Điều này tuân thủ nguyên tắc tính bất biến (immutability) của lịch sử log.
  - Gọi lệnh `celery_app.send_task()` để đẩy mã ID mới này vào hàng đợi (queue) của Celery, chờ Worker bắt lấy để chạy lại.
  - Lập tức trả về cho Client mã **`HTTP 202 Accepted`** (thể hiện việc server đã tiếp nhận yêu cầu và sẽ xử lý ngầm).

---

## 3. Kiến trúc Kiểm thử (Test Architecture)

Hệ thống được thiết kế theo hướng **Testability** rất cao, cho phép chia làm 2 tầng kiểm thử:

### 3.1. Automated Test (Unit / Integration Test bằng Pytest)
Được đặt trong file `tests/test_api_jobs.py`. Tầng test này chạy với tốc độ chớp nhoáng nhờ các nguyên lý:
1. **Mocking Redis (`fakeredis`):** Thay vì cần một server Redis tốn RAM, test tự động dựng một "Redis ảo" ngay trong bộ nhớ Python.
2. **FastAPI `TestClient`:** Giả lập mạng cục bộ, gọi thẳng vào bộ định tuyến (router) của ứng dụng mà không cần phải mở port thật.
3. **Dependency Overrides:** Sử dụng `app.dependency_overrides` để đánh tráo (swap) `JobManager` kết nối với Redis thật thành `JobManager` kết nối với `fakeredis`.
4. **Mocking Celery (`unittest.mock.patch`):** Việc gọi `celery.send_task` sẽ làm ứng dụng treo vì nó cố kết nối đến Broker (Redis). Để giải quyết, bài test dùng `@patch("app.core.celery_app.celery_app.send_task")` để chặn (intercept) hành vi này lại, chỉ đơn giản kiểm tra xem hàm đó có được gọi với đúng `new_job_id` hay không là đủ.

### 3.2. Manual / End-to-End Test
Được thiết kế qua file kịch bản `tests/test_manual_jobs.py` và `Swagger UI`.
- Đây là bài test yêu cầu tất cả mọi thành phần (FastAPI Server, Docker, Redis thực tế, Network) phải hoạt động đồng thời.
- Mô phỏng hành vi của người dùng từ bên ngoài bằng thư viện `requests` thực thụ.

---

## 4. Hướng dẫn chạy Test trên Ubuntu / Linux

### Bước 1: Chuẩn bị môi trường
Mở Terminal của Ubuntu (hoặc kết nối qua SSH vào Linux Server) và đi tới thư mục dự án:
```bash
cd ~/hoibantron-document-ingestion-pipeline-with-monitoring

# Bật môi trường ảo
source .venv/bin/activate

# Đảm bảo cài đặt đủ thư viện
pip install -r requirements.txt
```

### Bước 2: Chạy Automated Test (Pytest)
Ở cách này, bạn **KHÔNG CẦN** phải bật Docker hay bật Uvicorn Server.
Đứng ở thư mục gốc của dự án, bạn thêm biến môi trường `PYTHONPATH` để Python tìm thấy code trong thư mục `src`:

```bash
PYTHONPATH=src pytest tests/test_api_jobs.py -v
```

**Kết quả kỳ vọng:**
```text
test_get_job_not_found PASSED
test_get_job_success PASSED
test_retry_job_not_found PASSED
test_retry_job_not_failed PASSED
test_retry_job_success PASSED
```

### Bước 3: Chạy Manual Test (End-to-End)
Cách này giả lập môi trường Production thực tế. Yêu cầu Ubuntu đã cài đặt Docker Compose.

**1. Khởi động CSDL Redis bằng Docker:**
```bash
docker compose up -d redis
```
*(Bạn có thể chạy `docker ps` để đảm bảo container `fpt-redis` đang ở trạng thái UP).*

**2. Bật Server API ở cửa sổ Terminal 1:**
```bash
cd src
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

**3. Mở một cửa sổ Terminal 2 mới (để test thử):**
Đứng tại thư mục gốc của dự án, bật virtual environment:
```bash
source .venv/bin/activate

# Chạy kịch bản test bằng Python
PYTHONPATH=src python tests/test_manual_jobs.py
```
*(File này sẽ tự động sinh dữ liệu rác, gọi lệnh GET và POST Retry, sau đó in ra Terminal kết quả JSON phản hồi thực tế từ Server).*

**4. Dùng lệnh cURL (Tùy chọn cho Linux cứng):**
Nếu không muốn chạy script Python, bạn có thể tự gọi API bằng cURL trên Terminal Ubuntu:
```bash
# 4.1. Đầu tiên phải tạo 1 job bằng python
PYTHONPATH=src python -c "from app.services.job_manager import JobManager; from app.schemas.job import JobStatus; jm = JobManager(); jm.create_job('job-curl-1'); jm.update_status('job-curl-1', JobStatus.FAILED)"

# 4.2. Gọi API GET để xem
curl -X GET "http://localhost:8000/jobs/job-curl-1" | jq .

# 4.3. Gọi API POST để retry
curl -X POST "http://localhost:8000/jobs/job-curl-1/retry" | jq .
```
*(Lưu ý: Bạn có thể cần cài đặt thêm `jq` thông qua lệnh `sudo apt install jq` để in JSON cho đẹp mắt trên Linux).*
