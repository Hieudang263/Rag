# Hướng Dẫn Setup & Cấu Hình Supabase CDC + Debezium Server

Tài liệu này hướng dẫn chi tiết cách thiết lập kết nối **Change Data Capture (CDC)** từ **Supabase Cloud PostgreSQL** về **Debezium Server** và nạp tự động vào Qdrant Vector DB qua Apache Kafka.

---

## 1. Cấu Hình Phía Supabase Cloud (PostgreSQL SQL Editor)

### Bước 1.1: Đặt `REPLICA IDENTITY FULL` Cho 4 Bảng B2C
Chạy lệnh sau trên Supabase SQL Editor để đảm bảo khi có sự kiện `UPDATE` hoặc `DELETE`, Debezium thu thập đầy đủ thông tin dòng trước/sau:

```sql
ALTER TABLE public.categories REPLICA IDENTITY FULL;
ALTER TABLE public.products REPLICA IDENTITY FULL;
ALTER TABLE public.policies REPLICA IDENTITY FULL;
ALTER TABLE public.reviews REPLICA IDENTITY FULL;
```

### Bước 1.2: Tạo Publication Cho Debezium
Tạo publication `dbz_b2c_publication` công khai 4 bảng cho Debezium lắng nghe WAL:

```sql
CREATE PUBLICATION dbz_b2c_publication FOR TABLE categories, products, policies, reviews;
```

---

## 2. Cấu Hình Biến Môi Trường (`.env`) & Bridge Mạng `6tunnel` (IPv6 WARP)

### 2.1 Luồng Mạng & Kiến Trúc Cầu Nối IPv6
Do Supabase Direct Postgres sử dụng địa chỉ IPv6 (`2406:da18:1f7e:b102:d8db:b35b:7fe1:3876:5432`) và Docker Desktop VM (trên Windows/WSL2) không hỗ trợ routing IPv6 qua giao diện WARP của host, dự án sử dụng `6tunnel` làm cầu nối chuyển tiếp IPv4 $\rightarrow$ IPv6:

```text
[ Debezium (Docker Container) ]
       │
       ▼ (IPv4: host.docker.internal:5433)
[ 6tunnel Bridge trên WSL2 Ubuntu ]
       │
       ▼ (IPv6 qua Cloudflare WARP)
[ Supabase Direct Postgres:5432 ]
```

### 2.2 Cấu Hình `.env`
Cập nhật thông tin kết nối Supabase Postgres qua `host.docker.internal:5433` trong file `.env`:

```ini
# Supabase Cloud Postgres Direct Connection & CDC qua 6tunnel Bridge
SUPABASE_DB_HOST=host.docker.internal
SUPABASE_DB_PORT=5433
SUPABASE_DB_NAME=postgres
SUPABASE_DB_USER=postgres
SUPABASE_DB_PASSWORD=hoibantron1
SUPABASE_POSTGRES_URL=postgresql://postgres:hoibantron1@host.docker.internal:5433/postgres
```

### 2.3 Cơ Chế Tự Động Khởi Chạy Bridge (`scripts/setup_warp_tunnel.sh`)
Hệ thống đã tích hợp script tự động `./scripts/setup_warp_tunnel.sh` vào `Makefile` (`make up`, `make tunnel`) và `./run_project.sh`:
- **Tự động kiểm tra / cài đặt Cloudflare WARP (`warp-cli`)**: Tự động thêm Cloudflare GPG key, repo và cài `cloudflare-warp` nếu máy chưa có.
- **Tự động đăng ký & kết nối WARP**: Tự gọi `warp-cli registration new` & `warp-cli connect`.
- **Tự động kiểm tra / cài đặt `6tunnel`**: Tự chạy `apt-get install -y 6tunnel` nếu chưa có.
- **Tự động mở port 5433**: Lắng nghe IPv4 ở port `5433` local và forward sang `db.kkqwkqqudospczslfyrc.supabase.co:5432` (IPv6).

### 2.4 Hướng Dẫn Cài Đặt Thủ Công Cloudflare WARP (Nếu Cần)
Nếu muốn cài đặt thủ công Cloudflare WARP trên WSL2 Ubuntu, bạn thực hiện 3 bước sau:

```bash
# 1. Thêm GPG key & APT repo của Cloudflare
curl -fsSL https://pkg.cloudflareclient.com/pubkey.gpg | sudo gpg --yes --dearmor --output /usr/share/keyrings/cloudflare-warp-archive-keyring.gpg
echo "deb [signed-by=/usr/share/keyrings/cloudflare-warp-archive-keyring.gpg] https://pkg.cloudflareclient.com/ $(lsb_release -cs) main" | sudo tee /etc/apt/sources.list.d/cloudflare-client.list

# 2. Cập nhật APT & cài đặt cloudflare-warp
sudo apt-get update && sudo apt-get install -y cloudflare-warp

# 3. Đăng ký tài khoản WARP mới & kết nối
warp-cli registration new
warp-cli connect
```

---

## 3. Khởi Chạy Container `fpt-debezium`

Chỉ cần chạy lệnh một-chạm duy nhất:

```bash
make up
# Hoặc
./run_project.sh
```

Hệ thống sẽ tự động khởi chạy `6tunnel` bridge trước, sau đó mới dựng Docker stack Debezium.

Xem log kiểm tra kết nối Debezium:
```bash
docker logs -f fpt-debezium
```
*(Nếu thấy log `Successfully tested connection for jdbc:postgresql://host.docker.internal:5433/postgres` và `Starting streaming` nghĩa là Debezium đã kết nối thành công với Supabase WAL replication).*

---

## 4. Kịch Bản Kiểm Thử Sự Kiện CDC Thực Tế

### 4.1 Thêm Mới Sản Phẩm (`INSERT INTO products`)
Chạy lệnh SQL trên Supabase:
```sql
INSERT INTO public.products (id, category_id, name, slug, description, price, stock_quantity, is_active)
VALUES (
  'a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11'::uuid,
  1,
  'Áo Sơ Mi Nam Oxford Premium',
  'ao-so-mi-oxford',
  'Chất liệu Cotton Oxford thoáng mát, phom dáng đẹp.',
  350000,
  20,
  true
);
```
👉 **Kỳ vọng:** `docker logs fpt-ingest-worker` thông báo `Đã upsert CDC sản phẩm 'Áo Sơ Mi Nam Oxford Premium' [doc_id=...]`.

### 4.2 Sửa Đổi Trạng Thái `is_active = false` (Ẩn Sản Phẩm)
```sql
UPDATE public.products
SET is_active = false
WHERE id = 'a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11'::uuid;
```
👉 **Kỳ vọng:** `fpt-ingest-worker` tự động chuyển hướng sang xóa point vector tương ứng khỏi Qdrant (`Đã xóa vector sản phẩm is_active=False [id=a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11]`).

### 4.3 Xóa Dòng Dữ Liệu (`DELETE FROM products`)
```sql
DELETE FROM public.products
WHERE id = 'a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11'::uuid;
```
👉 **Kỳ vọng:** Debezium phát Tombstone/Delete message $\rightarrow$ Worker xóa sạch vector khỏi Qdrant.
