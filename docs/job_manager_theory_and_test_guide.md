# Job Manager: Lý thuyết và Hướng dẫn Kiểm thử

## 1. Mục Đích & Vai Trò Của Module
Module `job_manager` (`src/app/services/job_manager.py`) đóng vai trò là lõi quản lý tiến trình của các tác vụ chạy nền (background tasks/jobs) trong hệ thống Ingestion Pipeline.

Vì xử lý tài liệu (Document Ingestion/Chunking) thường tốn nhiều thời gian và tài nguyên, hệ thống cần xử lý bất đồng bộ thông qua mô hình Worker (chuẩn bị tích hợp **Celery**). Job Manager giúp theo dõi xem tài liệu đang ở trạng thái nào, có thành công hay báo lỗi không.

## 2. Lý Thuyết: "One-Way Transition"

### 2.1 Máy trạng thái (State Machine) & Nguyên tắc "One-Way Transition"
Một tính năng quan trọng nhất của `job_manager` là bảo vệ luồng trạng thái không bị sửa đổi sai trái (transition validation).

**Sơ đồ chuyển đổi trạng thái hợp lệ:**
```mermaid
graph LR
    A[QUEUED] -->|Worker Pick Up| B(RUNNING)
    B -->|Xử lý Xong| C{SUCCEEDED}
    B -->|Có Lỗi| D{FAILED}
    A -->|Có Lỗi Mạng...| D
```

**Nguyên tắc One-Way Transition (Một chiều):**
Trạng thái chỉ được tiến lên, không được lùi lại.
- Không thể đổi một Job từ `SUCCEEDED` hoặc `FAILED` quay ngược về `RUNNING` (Bảo vệ tính bất biến của kết quả cuối).
- Không thể "nhảy cóc" từ `QUEUED` sang `SUCCEEDED` mà chưa đi qua `RUNNING`.
- Nếu phát hiện vi phạm, hệ thống tự động ném ra lỗi `InvalidTransitionError`.

### 2.2 Job Schema (`src/app/schemas/job.py`)
Mỗi Job được định nghĩa nghiêm ngặt qua Pydantic gồm:
- `id` (str): Mã tác vụ.
- `status` (JobStatus): Trạng thái.
- `created_at` & `updated_at`: Thời gian (chuẩn UTC).
- `result` (dict): Chứa thông tin khi thành công (VD: số lượng chunks cắt được, file_path,...).
- `error` (str): Lưu trữ traceback hoặc mã lỗi dùng cho Monitoring khi thất bại.

---

## 3. Hướng Dẫn Chạy Kiểm Thử (Testing)

Test suite cho module này nằm tại `tests/test_job_manager.py`. Nó sử dụng `fakeredis` để giả lập Redis, cho phép chạy test ngay lập tức mà không cần phải bật container Redis bằng Docker.

### 3.1 Chạy Toàn Bộ Test Cases
Đảm bảo bạn đã kích hoạt môi trường ảo (venv) trên Terminal, sau đó chạy lệnh:

```bash
# Vì dự án đã cấu hình pythonpath trong pyproject.toml, bạn chỉ cần gõ lệnh sau:
pytest tests/test_job_manager.py -v
```

### 3.2 Các Ca Kiểm Thử Đã Thiết Lập
Các test case đã được viết sẵn đảm bảo cover 100% logic:

1. **`test_create_and_get_job`**: Kiểm tra việc khởi tạo Job luôn mang trạng thái mặc định là `QUEUED`, kết quả `result` / `error` bằng `None`. Nếu tạo trùng ID sẽ báo lỗi.
2. **`test_list_jobs`**: Kiểm tra khả năng lấy toàn bộ danh sách tác vụ từ hệ thống.
3. **`test_valid_state_transitions`**: Giả lập kịch bản lý tưởng: `QUEUED -> RUNNING -> SUCCEEDED`. Ở bước `SUCCEEDED`, lưu thử data giả (như `{"files_processed": 5}`) và xác minh data có được lưu đúng không.
4. **`test_invalid_one_way_transition_from_succeeded`**: Bắt lỗi nếu cố ý ép Job đã hoàn thành (`SUCCEEDED`) quay về chạy lại (`RUNNING` / `QUEUED`).
5. **`test_invalid_jump_transition_queued_to_succeeded`**: Bắt lỗi hành vi update láo (nhảy thẳng từ hàng đợi sang hoàn thành).
6. **`test_invalid_one_way_transition_from_failed`**: Đảm bảo Job thất bại (`FAILED`) cũng được chốt cứng trạng thái cuối.

> **💡 Mẹo:** Việc tích hợp sẵn `result` và `error` ở module này giúp cho team sau này có thể dễ dàng gọi API check trạng thái từ Frontend (thông qua Long Polling hoặc WebSocket) để hiển thị thanh tiến trình xử lý tài liệu cho người dùng.


# Vấn đề Race Condition (Xung đột ghi đồng thời):

Hiện tại hàm update_status thực hiện 2 bước độc lập: Lấy data từ Redis (get_job) $\rightarrow$ Sửa data trên RAM $\rightarrow$ Lưu lại vào Redis (redis.set).
Rủi ro: Nếu 2 worker cùng cố cập nhật 1 Job ở cùng 1 phần nghìn giây, có thể xảy ra tình trạng ghi đè trạng thái.
Giải pháp tương lai: Tích hợp thêm cơ chế khóa phân tán (Distributed Lock) của Redis hoặc dùng Redis Pipeline/Transaction để bắt buộc xử lý nguyên tử (Atomic).
Nghẽn bộ nhớ khi list_jobs quá lớn (OOM Risk):

Hàm list_jobs đang kéo toàn bộ các Job ID và parse mọi Job lên RAM cùng lúc.
Rủi ro: Nếu có 1 triệu Job trong Redis, gọi hàm này sẽ làm đầy RAM của API Server.
Giải pháp tương lai: Chuyển sang cơ chế phân trang (Pagination) bằng lệnh SSCAN của Redis thay vì lấy toàn bộ bằng SMEMBERS.
