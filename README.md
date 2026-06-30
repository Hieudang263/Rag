# Document Ingestion Pipeline with Monitoring

Hệ thống nạp và truy vấn tài liệu chạy hoàn toàn local via Docker Compose.

**Stack:** FastAPI · Ollama · Qdrant · LangChain

---

## Yêu cầu

| Công cụ | Phiên bản tối thiểu | Ghi chú |
|---|---|---|
| Windows + WSL2 | WSL2 (không phải WSL1) | Bật từ PowerShell: `wsl --set-default-version 2` |
| Docker Desktop | 4.x trở lên | Phải bật **WSL Integration** cho distro đang dùng |
| Git | bất kỳ | Để clone repo |
| RAM trống | ≥ 3 GB | Kiểm tra trước khi chạy |

---

## Cài đặt lần đầu (chỉ làm 1 lần)

### 1. Bật WSL Integration trong Docker Desktop

```
Docker Desktop → Settings → Resources → WSL Integration
→ Bật toggle distro của bạn (Ubuntu/Debian/...)
→ Apply & Restart
```

### 2. Clone repo

```bash
git clone <repo-url>
cd hoibantron-document-ingestion-pipeline-with-monitoring
```

### 3. Thêm user vào group docker (tránh phải sudo mỗi lần)

```bash
sudo usermod -aG docker $USER
```

Sau đó **đóng terminal WSL và mở lại**, hoặc trên Windows chạy:

```powershell
wsl --shutdown
```

Rồi mở WSL lại. Kiểm tra:

```bash
groups   # phải thấy "docker" trong danh sách
```

### 4. Chạy bootstrap

```bash
bash scripts/bootstrap.sh
```

Script kiểm tra WSL2 active, Docker daemon chạy và RAM ≥ 3GB. Nếu pass hết thì sẵn sàng.

### 5. Tạo file `.env`

```bash
cp .env.example .env
```

File `.env.example` đã có sẵn trong repo với giá trị mặc định, copy là dùng được ngay.

---

## Chạy hệ thống

### Bước 1 — Build và khởi động stack

```bash
docker compose up --build -d
```

Lần đầu sẽ pull image Qdrant + Ollama (~vài phút tuỳ mạng).

### Bước 2 — Theo dõi trạng thái

```bash
docker compose ps
```

Đợi đến khi `fpt-qdrant` và `fpt-ollama` hiện `healthy`. `fpt-api` sẽ `unhealthy` ở bước này là bình thường.

### Bước 3 — Pull model Ollama (chỉ làm 1 lần, ~2 GB)

```bash
docker exec fpt-ollama ollama pull llama3.2
```

Đợi hoàn tất. Kiểm tra:

```bash
docker exec fpt-ollama ollama list
# phải thấy: llama3.2:latest
```

### Bước 4 — Xác nhận toàn bộ stack healthy

```bash
docker compose ps
# cả 3 service phải là (healthy)

curl http://localhost:8000/ready
# → {"status":"ok", "checks": {"qdrant":{"ok":true}, "ollama":{"ok":true}, "model":{"ok":true}}}
```

---

## Test nghiệm thu

```bash
# 1. Liveness
curl http://localhost:8000/health

# 2. Readiness (Qdrant + Ollama + model)
curl http://localhost:8000/ready

# 3. Diagnostic với latency
curl http://localhost:8000/health/detailed

# 4. Chunking API
curl -X POST http://localhost:8000/ingest/chunk \
  -H "Content-Type: application/json" \
  -d '{"text":"Nội dung thử nghiệm chunking pipeline.","source":"test.txt"}'

# 5. Ingestion MVP (đọc data/inbox → embed → upsert Qdrant)
curl -X POST http://localhost:8000/ingest/run

# 6. Kiểm tra vector trong Qdrant
docker exec fpt-api python3 -c "
import urllib.request, json
r = urllib.request.urlopen('http://qdrant:6333/collections/documents')
print(json.dumps(json.loads(r.read()), indent=2))
"
```

Hoặc chạy script có sẵn:

```bash
bash scripts/test_health.sh
bash scripts/test_ingest.sh
```

---

## Thêm tài liệu để ingest

Đặt file `.txt` hoặc `.md` vào thư mục `data/inbox/`:

```bash
cp your-document.txt data/inbox/
curl -X POST http://localhost:8000/ingest/run
```

---

## Dừng / Khởi động lại

```bash
# Dừng (giữ nguyên data volume)
docker compose down

# Khởi động lại (không build lại)
docker compose up -d

# Xoá toàn bộ kể cả data (phải pull model lại)
docker compose down -v
```

---

## Cấu trúc thư mục

```
.
├── data/inbox/          # Thả file TXT/MD vào đây để ingest
├── docs/                # Tài liệu bổ sung
├── scripts/
│   ├── bootstrap.sh     # Kiểm tra môi trường trước khi chạy
│   ├── test_health.sh   # Test /health và /ready
│   └── test_ingest.sh   # Test POST /ingest/run
├── src/app/
│   ├── api/routes/      # Endpoint definitions
│   ├── clients/         # Qdrant client
│   ├── controllers/     # Business logic
│   ├── services/        # chunking / embedding / reader
│   └── core/config.py   # Tất cả config từ env vars
├── docker-compose.yml
├── Dockerfile
└── .env                 # Tạo tay, không commit lên git
```

---

## Biến môi trường quan trọng

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `MODEL_NAME` | `llama3.2` | Model Ollama dùng để embed |
| `CHUNK_SIZE` | `500` | Số ký tự tối đa mỗi chunk |
| `CHUNK_OVERLAP` | `50` | Số ký tự trùng lặp giữa 2 chunk |
| `VECTOR_SIZE` | `3072` | Chiều vector (llama3.2 = 3072) |
| `COLLECTION_NAME` | `documents` | Tên collection trong Qdrant |
| `INGEST_FOLDER` | `/app/data/inbox` | Thư mục đọc file trong container |
