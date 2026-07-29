# Gợi Ý Các Nguồn Ingestion File DOCX Hoàn Toàn Miễn Phí (100% Free Sources)

Tài liệu này tổng hợp các giải pháp mở rộng nguồn nhận file `.docx` cho hệ thống **Document Ingestion Pipeline**. Tất cả các phương án bên dưới đều **hoàn toàn miễn phí**, không yêu cầu thẻ tín dụng (Credit Card) hay đăng ký dịch vụ trả phí.

---

## 📋 Danh Sách Các Nguồn Ingestion Miễn Phí

### 1. 🤖 Telegram Bot API (Kênh Chatbot)
* **Chi phí**: `$0` (Miễn phí 100%, không giới hạn số lượng tin nhắn/file).
* **Cách hoạt động**:
  * Tạo Bot dễ dàng qua `@BotFather` trên Telegram (mất ~1 phút).
  * Mỗi khi người dùng kéo/thả hoặc gửi file `.docx` vào chat với Bot, Telegram sẽ kích hoạt Webhook (hoặc Long Polling) tới FastAPI.
  * Server tải file đính kèm qua Telegram Bot API và đẩy vào Celery Pipeline.
* **Ưu điểm**:
  * Trải nghiệm người dùng tuyệt vời, thử nghiệm nhanh trên cả máy tính lẫn di động.
  * Hỗ trợ phản hồi kết quả tóm tắt / trạng thái xử lý tài liệu ngược lại cho người dùng ngay trong ô chat.

---

### 2. 📂 Local Folder Watcher (`watchdog` Python Library)
* **Chi phí**: `$0` (Thuần code Python trên môi trường Local / Server).
* **Cách hoạt động**:
  * Sử dụng thư viện open-source `watchdog` để giám sát một thư mục cụ thể (ví dụ: `./data/incoming_docs`).
  * Khi có bất kỳ file `.docx` mới nào được chép hoặc thả vào thư mục này, sự kiện `on_created` được kích hoạt và gửi job tự động vào Celery Worker.
* **Ưu điểm**:
  * Chạy hoàn toàn Offline 100%, không phụ thuộc mạng internet.
  * Phù hợp cho việc gom file tự động từ máy trạm hoặc ổ đĩa mạng nội bộ (NAS/Shared Drive).

---

### 3. 📧 Email Attachment Ingestion (IMAP / Gmail / Outlook Personal)
* **Chi phí**: `$0` (Sử dụng ngay tài khoản Gmail / Outlook miễn phí sẵn có).
* **Cách hoạt động**:
  * Tạo 1 **App Password** cho tài khoản Gmail/Outlook.
  * Tạo 1 task định kỳ (Celery Beat / Cron job) dùng thư viện `imaplib` hoặc `aioimaplib` kết nối tới hòm thư.
  * Đọc các email mới có gắn nhãn hoặc chứa file đính kèm dạng `.docx` -> tải file đính kèm xuống và đẩy vào Pipeline.
* **Ưu điểm**:
  * Tự động hóa quy trình nhận báo cáo, hợp đồng gửi qua email hàng ngày.

---

### 4. 🌐 Public URL / Webhook Downloader (HTTP Ingest Endpoint)
* **Chi phí**: `$0`.
* **Cách hoạt động**:
  * Cung cấp một API Endpoint đơn giản: `POST /api/v1/ingest/url` nhận tham số `{ "file_url": "https://example.com/document.docx" }`.
  * FastAPI Service sử dụng `httpx` hoặc `requests` để tải file `.docx` từ đường link công khai về lưu tạm và kích hoạt Pipeline.
* **Ưu điểm**:
  * Cho phép bất kỳ ứng dụng bên thứ 3 nào tích hợp gửi link tài liệu sang hệ thống.

---

### 5. 🐙 GitHub / GitLab Webhooks (Git Push Repository)
* **Chi phí**: `$0` (Dùng tài khoản GitHub / GitLab miễn phí).
* **Cách hoạt động**:
  * Đăng ký Webhook trên GitHub repository của dự án.
  * Khi có commit push file `.docx` mới vào thư mục `docs/` của repo, GitHub gửi sự kiện JSON tới FastAPI endpoint.
  * Pipeline tự động pull/download file raw mới nhất về để ingest.
* **Ưu điểm**:
  * Tích hợp mượt mà với quy trình quản trị tài liệu dạng **Docs-as-Code**.

---

### 6. 🗄️ MinIO Object Storage (Self-Hosted S3 Replacement)
* **Chi phí**: `$0` (Mã nguồn mở 100%).
* **Cách hoạt động**:
  * Thêm dịch vụ MinIO vào `docker-compose.yml` (chuẩn S3-compatible nhưng hoàn toàn miễn phí và có giao diện Web Dashboard trực quan).
  * Lắng nghe sự kiện Bucket Notification của MinIO để phát hiện khi nào file `.docx` được tải lên bucket.
* **Ưu điểm**:
  * Thay thế hoàn toàn cho S3 real/LocalStack với giao diện GUI cực kỳ chuyên nghiệp mà không mất phí.

---

## 📊 Bảng So Sánh & Đánh Giá

| Nguồn Ingestion | Mức Độ Dễ Triển Khai | Trải Nghiệm Người Dùng (UX) | Tính Năng Nổi Bật |
| :--- | :---: | :---: | :--- |
| **Telegram Bot** | ⭐⭐⭐⭐☆ (Rất dễ) | ⭐⭐⭐⭐⭐ (Tuyệt vời) | Phản hồi trực tiếp kết quả qua Chat |
| **Folder Watcher** | ⭐⭐⭐⭐⭐ (Cực dễ) | ⭐⭐⭐☆☆ (Đơn giản) | Chạy Offline 100%, không cần Internet |
| **Email IMAP** | ⭐⭐⭐☆☆ (Trung bình) | ⭐⭐⭐⭐☆ (Tiện lợi) | Tự động hóa xử lý văn bản từ Email |
| **URL Downloader** | ⭐⭐⭐⭐⭐ (Cực dễ) | ⭐⭐⭐☆☆ (Đơn giản) | Tích hợp linh hoạt qua HTTP REST API |
| **GitHub Webhook** | ⭐⭐⭐☆☆ (Trung bình) | ⭐⭐⭐☆☆ (Kỹ thuật) | Chuẩn Docs-as-Code cho Developer |
| **MinIO Storage** | ⭐⭐⭐⭐☆ (Dễ) | ⭐⭐⭐⭐☆ (Giao diện WebUI) | Thay thế S3 hoàn chỉnh, hoàn toàn local |

---

## 🎯 Lộ Trình Đề Xuất Thực Hiện (Roadmap)

1. **Bước 1**: Xây dựng **Local Folder Watcher (`watchdog`)** -> Giúp bạn dễ dàng test ingest hàng loạt file `.docx` bằng cách copy paste file vào folder local.
2. **Bước 2**: Triển khai **Telegram Bot** -> Tạo điểm nhấn giao diện tương tác độc đáo, phục vụ demo/testing cho người dùng cuối.
3. **Bước 3**: Mở rộng **URL Downloader API** -> Chuẩn hóa REST API nhận tài liệu từ nguồn bên ngoài.
