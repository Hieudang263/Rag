# Hướng Dẫn Tự Chạy & Demo Toàn Diện Hệ Thống Ingestion Đa Nguồn (Full Demo Guide)

Tài liệu này hướng dẫn chi tiết từng bước từ **A đến Z** cách chạy hệ thống, test đầy đủ 5 nguồn dữ liệu, xem log chuyên biệt và thử nghiệm các trường hợp ngoại lệ (nạp trùng file, xóa file, dedup đa nguồn).

---

## 🚀 Bước 1: Khởi Động Hệ Thống Một-Chạm (Fresh Start)

Mở Cửa sổ Terminal tại thư mục gốc của dự án và chạy duy nhất lệnh sau:

```bash
make up
```

### 🔍 Kiểm tra trạng thái hệ thống:
Chạy lệnh bên dưới để đảm bảo toàn bộ **12 dịch vụ** đều ở trạng thái `Up / Healthy`:
```bash
docker compose ps
```

*Danh sách các container hoạt động:*
* `fpt-api`: Server API chính (FastAPI).
* `fpt-qdrant`: Cơ sở dữ liệu Vector DB.
* `fpt-ollama`: Mô hình AI Embedding & LLM.
* `fpt-redis`: Bộ nhớ đệm Job & State Manager.
* `fpt-kafka`: Message Queue truyền sự kiện.
* `fpt-ingest-worker`: Worker nạp file chính.
* `fpt-scheduler`: Tiến trình lập lịch & canh gác Email/GDrive/S3.
* `fpt-file-watcher`: Tiến trình canh gác thư mục `data/inbox`.
* `fpt-localstack`: Dịch vụ giả lập AWS S3 & SQS.
* `fpt-webhook-receiver`: FastAPI nhận Webhook từ Google Drive & Telegram.
* `fpt-tunnel-registrar`: Tự động dò URL Cloudflare Tunnel và dán Webhook.
* `fpt-cloudflared`: Đường truyền Cloudflare Quick Tunnel HTTPS.

---

## 🧪 Bước 2: Test Nạp Tài Liệu Từ 5 Nguồn Dữ Liệu

### 1️⃣ Nguồn 1: Local Upload (Thả file thủ công)
* **Thao tác**: Copy hoặc kéo/thả 1 file tài liệu `.docx` hoặc `.pdf` (Ví dụ: `HopDong_Local.pdf`) vào thư mục **`data/inbox/`** trên máy bạn.
* **Kết quả**: `file_watcher` phát hiện tức thì ➔ nạp vào Qdrant.

### 2️⃣ Nguồn 2: S3 LocalStack (S3 Object Storage)
* **Thao tác**: Chạy lệnh seed file lên S3 giả lập:
  ```bash
  make s3-seed FILE="data/inbox/HopDong_Local.pdf"
  ```
* **Kết quả**: File được tải lên S3 ➔ SQS phát sự kiện ➔ Nạp vào Qdrant + tự động lưu bản sao tại **`data/s3/`**.

### 3️⃣ Nguồn 3: Google Drive Stream (Real-Time Webhook)
* **Thao tác**: Mở thư mục Google Drive đã liên kết trên trình duyệt, upload hoặc tạo mới 1 file (Ví dụ: `BaoCao_GDrive.docx`).
* **Kết quả**: Google phát Webhook về máy bạn trong **1-2 giây** ➔ Nạp vào Qdrant + tự động lưu bản sao tại **`data/gdrive/`**.

### 4️⃣ Nguồn 4: Telegram Bot (Chatbot Interactive)
* **Thao tác**:
  1. Mở Telegram, bấm vào link ô chat với Bot: **[https://t.me/hieu_doc_ingest_bot](https://t.me/hieu_doc_ingest_bot)**.
  2. Gửi đính kèm file tài liệu (Ví dụ: `TaiLieu_Tele.pdf`).
* **Kết quả**: Bot tự động trả lời trong chat ➔ Nạp vào Qdrant + tự động lưu bản sao tại **`data/telegram/<chat_id>/`**.

### 5️⃣ Nguồn 5: Email Gmail (IMAP IDLE Push)
* **Thao tác**: Gửi một Email đến địa chỉ Gmail của hệ thống với:
  * **Tiêu đề (Subject)**: chứa từ khóa `INGEST` (Ví dụ: `[INGEST] Hop Dong Mau`).
  * **File đính kèm**: Gửi kèm file `.pdf` hoặc `.docx`.
* **Kết quả**: Gmail server bắn Socket notification ➔ Nạp vào Qdrant + tự động lưu bản sao tại **`data/email/<uid>/`**.

---

## 🔍 Bước 3: Lệnh Xem Log Chuyên Biệt Cho Từng Nguồn (Live Log Streaming)

Để theo dõi chi tiết quá trình xử lý của từng nguồn không bị trôi log, mở Terminal và chạy các lệnh tương ứng:

```bash
# 1. Log Nguồn Local Upload (file_watcher)
docker compose logs -f file-watcher

# 2. Log Nguồn S3 (LocalStack + SQS)
docker compose logs -f localstack scheduler ingest-worker | grep --line-buffered -iE "s3|sqs"

# 3. Log Nguồn Google Drive (Webhook Real-Time)
docker compose logs -f scheduler ingest-worker | grep --line-buffered -iE "gdrive|rclone"

# 4. Log Nguồn Telegram Bot (Chatbot Events)
docker compose logs -f scheduler ingest-worker | grep --line-buffered -i "telegram"

# 5. Log Nguồn Email Gmail (IMAP IDLE Push)
docker compose logs -f scheduler ingest-worker | grep --line-buffered -iE "email|imap"
```

---

## ⚠️ Bước 4: Test Các Trường Hợp Ngoại Lệ & Tính Năng Nâng Cao (Edge Cases)

### 🔴 Case 1: Nạp lại CÙNG 1 FILE trên CÙNG 1 NGUỒN (Same-Source Deduplication)
* **Thử nghiệm**: Upload lại file `HopDong_Local.pdf` vào `data/inbox/` lần thứ 2.
* **Kết quả trong log**:
  ```text
  Nạp 'HopDong_Local.pdf' xong [action=skipped_duplicate, chunks=0]
  ```
* **Giải thích**: Hệ thống phát hiện file trùng tên & trùng nguồn ➔ **Bỏ qua không nạp lại**.

---

### 🟣 Case 2: Nạp CÙNG 1 NỘI DUNG từ 2 NGUỒN KHÁC NHAU (Cross-Source Content Dedup)
* **Thử nghiệm**:
  1. Gửi file `HopDong.pdf` qua Telegram Bot.
  2. Upload đúng file `HopDong.pdf` đó (hoặc đổi tên thành `HopDong_Copy.pdf`) lên Google Drive.
* **Kết quả trong log**:
  ```text
  Nạp 'gdrive/HopDong_Copy.pdf' xong [action=skipped_duplicate_content, chunks=0]
  ```
* **Giải thích**:
  * Hệ thống kiểm tra mã băm SHA256 `content_hash` thấy trùng nội dung với Telegram ➔ **Bỏ qua bước chạy AI Embedding (0ms latency)**.
  * Tự động bổ sung tên nguồn mới vào mảng `source_aliases` trong Qdrant.
  * Thư mục `data/gdrive/` vẫn cất đủ bản sao file đĩa.

---

### 🔵 Case 3: Xóa File qua Telegram Bot (`/delete`)
* **Thử nghiệm**:
  1. Mở chat Telegram với Bot, gõ lệnh `/list` ➔ Bot liệt kê các file bạn đã gửi.
  2. Gõ lệnh: `/delete TaiLieu_Tele.pdf`.
  *(💡 **Mẹo MỚI**: Bạn có thể vuốt/nhấn giữ vào tin nhắn chứa file đó ➔ Chọn **Reply (Trả lời)** ➔ Gõ chữ `/delete` và gửi. Bot sẽ tự lấy tên file và xóa cực kỳ tiện lợi!)*
* **Kết quả**:
  * Bot nhắn lại: *"Đã xóa 'TaiLieu_Tele.pdf' khỏi hệ thống."*
  * File trong thư mục `data/telegram/<chat_id>/TaiLieu_Tele.pdf` trên máy bạn **bị xóa sạch**.
  * Nếu file này có ở nguồn khác ➔ Đôn (Promote) nguồn khác làm Primary, giữ nguyên vector AI.
  * Nếu không có ở nguồn nào khác ➔ Qdrant xóa hoàn toàn vector.

---

### 🟡 Case 4: Xóa File qua Email (`INGEST DELETE`)
* **Thử nghiệm**: Gửi Email với tiêu đề chứa từ khóa `DELETE` (Ví dụ: `[INGEST] DELETE Hop Dong Mau`).
* **Kết quả**:
  * Hệ thống nhận dạng từ khóa `DELETE` ➔ Phát sự kiện `REMOVED`.
  * File trong `data/email/` và điểm vector tương ứng trong Qdrant bị xóa triệt để.

---

### 🟢 Case 5: Xóa File trên Google Drive
* **Thử nghiệm**: Xóa file `BaoCao_GDrive.docx` trên giao diện Google Drive Web.
* **Kết quả**:
  * Google phát sự kiện `REMOVED` qua Webhook trong 1-2 giây.
  * File bản sao local trong `data/gdrive/BaoCao_GDrive.docx` và vector trong Qdrant tự động bị dọn dẹp sạch sẽ.

---

## 🧹 Bước 5: Làm Sạch & Dọn Dẹp (Reset & Clean)

* **Reset lại toàn bộ bộ nhớ Vector DB (Nạp lại từ đầu)**:
  ```bash
  make reindex
  ```
* **Tắt toàn bộ hệ thống (Giữ lại dữ liệu đĩa)**:
  ```bash
  make down
  ```
