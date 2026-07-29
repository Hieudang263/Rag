# Hướng Dẫn Vận Hành & Xem Log 5 Nguồn Ingestion (Multi-Source Ingestion Guide)

Tài liệu này hướng dẫn chi tiết cách khởi động, sử dụng, công nghệ Real-Time và lệnh xem log chuyên biệt cho từng nguồn trong hệ thống **Document Ingestion Pipeline**.

---

## 👥 Hướng Dẫn Nhanh Dành Cho Đồng Nghiệp / Bạn Bè (Quick User Guide)

### 🤖 Nạp Tài Liệu Qua Telegram Bot (Dễ nhất - Ai cũng dùng được)
1. Bấm vào đường link mở ô chat với Bot: **[https://t.me/hieu_doc_ingest_bot](https://t.me/hieu_doc_ingest_bot)** (Username: `@hieu_doc_ingest_bot`).
2. Kéo/thả hoặc gửi đính kèm bất kỳ file tài liệu `.docx`, `.pdf`, `.txt`, `.md` nào vào ô chat với Bot.
3. **Quy trình tự động xảy ra**:
   * Hệ thống tự động tải và lưu bản sao file gốc trên đĩa server tại `data/telegram/<chat_id>/`.
   * Tự động cắt chunk, tạo vector embedding và nạp vào **Qdrant Vector DB**.
   * **Bot tự động nhắn tin phản hồi ngay lập tức**: *"Dạ em đã nạp xong file '...' vào tri thức AI rồi ạ!"*.

### 🔑 Dành Cho Developer Tự Host Máy Cá Nhân (Mỗi người 1 Bot riêng):
Nếu các bạn trong nhóm tự clone code và host riêng trên máy tính cá nhân, hãy tự tạo Bot riêng qua Telegram để không bị xung đột Webhook:
1. Mở Telegram, chat với **`@BotFather`** ➔ gõ `/newbot` để tạo con Bot mới của bạn.
2. Sao chép chuỗi **API Token** do BotFather cấp.
3. Dán vào file `.env` trên máy cá nhân:
   ```env
   TELEGRAM_WEBHOOK_ENABLED=true
   TELEGRAM_BOT_TOKEN=chuoi_token_cua_ban_o_day
   ```
4. Bật hệ thống: `make up && make gdrive-tunnel-up`.

---

## ⚡ 1. Bảng Tổng Hợp Công Nghệ Real-Time Sử Dụng (Real-Time Tech Stack)

| Nguồn Ingestion | Công Nghệ Real-Time Sử Dụng | Giao Thức / Chuẩn Kỹ Thuật | Mô Tả Luồng Hoạt Động |
| :--- | :--- | :--- | :--- |
| **1. Local Upload** | `watchdog` (Linux Inotify) | Linux File System Events | Bắt sự kiện tạo/sửa file trực tiếp từ Kernel Linux |
| **2. S3 (LocalStack)** | `AWS S3 Event` + `AWS SQS` | S3 Event Notification -> SQS | S3 tự đẩy message vào Queue khi có file mới |
| **3. Google Drive** | `Google Drive API` + `Cloudflare Tunnel` | HTTP Webhook Push Notification | Google tự gọi HTTP POST Webhook về FastAPI khi có đổi file |
| **4. Telegram Bot** | `Telegram Bot API` + `Cloudflare Tunnel` | Telegram Webhook -> SendMessage API | Telegram gọi Webhook real-time + Bot nhắn phản hồi |
| **5. Email (Gmail)** | `IMAP IDLE Protocol` | RFC 2177 TCP Socket Push | Gmail server chủ động bắn tin nhắn qua Socket khi có thư mới |

---

## 🏗️ 2. Mô Hình Kiến Trúc Phân Tách 5 Thư Mục Lưu Trữ (Clean Architecture)

Tất cả 5 nguồn dữ liệu được lưu trữ phân tách thành 5 thư mục riêng biệt trong `data/` (nằm song song, không nested), tránh hoàn toàn xung đột với `file_watcher` và tối ưu hiệu năng:

```text
data/
├── inbox/                  <-- CHỈ dành riêng cho Local File Watcher (Kéo thả tay từ máy local)
├── telegram/               <-- Lưu vĩnh viễn file gốc từ Telegram Bot theo chat_id
├── email/                  <-- Lưu vĩnh viễn file gốc đính kèm từ Email theo uid
├── gdrive/                 <-- Lưu vĩnh viễn bản sao file gốc từ Google Drive Stream
└── s3/                     <-- Lưu vĩnh viễn bản sao file gốc từ S3 (LocalStack)
```

---

## 🚀 3. Hướng Dẫn Khởi Động Hệ Thống

### 🔹 Khởi động toàn bộ Stack (Bao gồm cả S3 & Webhook):
```bash
# 1. Bật toàn bộ dịch vụ cơ bản
make up

# 2. Bật LocalStack S3 giả lập
make s3-up

# 3. Bật Telegram & Google Drive Webhook Tunnel
make gdrive-tunnel-up
```

---

## 📥 4. Chi Tiết Vận Hành Từng Nguồn

### 📂 Nguồn 1: Local Upload (Kéo thả tay)
* **Cách dùng**: Copy hoặc thả trực tiếp file `.docx`, `.pdf`, `.txt` vào thư mục `data/inbox/`.
* **Cơ chế**: `file_watcher` tự động bắt sự kiện inotify và nạp vào Qdrant.

### ☁️ Nguồn 2: LocalStack S3
* **Cách dùng**: Dùng lệnh `make s3-seed` để nạp file thử nghiệm:
  ```bash
  make s3-seed FILE="data/inbox/demo_incremental.txt"
  ```
* **Lưu trữ**: File vừa được nạp vào S3 vừa tự động lưu bản sao tại `data/s3/`.

### 🌐 Nguồn 3: Google Drive Stream
* **Cách dùng**: Upload hoặc chỉnh sửa file `.docx` trực tiếp trên thư mục Google Drive đã liên kết.
* **Lưu trữ**: Hệ thống phát hiện thay đổi real-time qua Webhook, nạp vào Qdrant và tự động lưu bản sao tại `data/gdrive/`.

### 🤖 Nguồn 4: Telegram Bot
* **Link trực tiếp**: [https://t.me/hieu_doc_ingest_bot](https://t.me/hieu_doc_ingest_bot)
* **Cách dùng**: Mở Telegram, nhắn tin hoặc gửi đính kèm file `.docx`/`.pdf` cho Bot.
* **Phản hồi**: Bot tự động nhắn tin lại trên Telegram khi nạp xong, đồng thời lưu file gốc tại `data/telegram/<chat_id>/`.

### 📧 Nguồn 5: Email (Gmail)
* **Cách dùng**: Dùng bất kỳ email nào gửi tới địa chỉ Gmail đã cấu hình trong `.env`.
* **Điều kiện**: Tiêu đề Email bắt buộc chứa từ khóa **`INGEST`** (Ví dụ: `[INGEST] Báo cáo`).
* **Lưu trữ**: Tự động bóc file đính kèm lưu tại `data/email/` và nạp vào Qdrant.

---

## 🔍 5. Lệnh Xem Log Chuyên Biệt Cho Từng Nguồn (Phân Biệt Rõ Ràng)

Mở Cửa sổ Terminal và chạy các lệnh dưới đây để xem riêng log cho từng nguồn:

### 1️⃣ Xem log Nguồn Local Upload (`file_watcher`):
```bash
docker compose logs -f file_watcher
```

### 2️⃣ Xem log Nguồn LocalStack S3:
```bash
docker compose logs -f localstack scheduler ingest-worker | grep --line-buffered -iE "s3|sqs"
```

### 3️⃣ Xem log Nguồn Google Drive Stream:
```bash
docker compose logs -f scheduler ingest-worker | grep --line-buffered -iE "gdrive|rclone"
```

### 4️⃣ Xem log Nguồn Telegram Bot (Chuyên biệt):
```bash
docker compose logs -f scheduler ingest-worker | grep --line-buffered -i "telegram"
```

### 5️⃣ Xem log Nguồn Email IMAP (Chuyên biệt):
```bash
docker compose logs -f scheduler ingest-worker | grep --line-buffered -iE "email|imap"
```

---

## 🛠️ 6. Quản Lý & Bảo Trì

* **Khởi động lại các worker sau khi đổi `.env`**:
  ```bash
  docker compose restart scheduler ingest-worker
  ```
* **Làm sạch bộ nhớ Qdrant để nạp lại từ đầu**:
  ```bash
  make reindex
  ```
