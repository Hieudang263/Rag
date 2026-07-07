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

Đặt file vào thư mục `data/inbox/` rồi chạy ingestion. Các định dạng được hỗ trợ:

| Định dạng | Cách đọc | Ghi chú |
|---|---|---|
| `.txt`, `.md` | Đọc text trực tiếp | — |
| `.pdf` | Trích text qua `pypdf` | Text-based; **PDF scan** fallback OCR nếu `OCR_ENABLED` |
| `.docx` | Trích text qua `python-docx` | Gồm cả text trong bảng |
| `.png`, `.jpg`, `.jpeg`, `.tiff`, `.bmp` | OCR qua Tesseract (`pytesseract`) | Cần `OCR_ENABLED=true` (mặc định) |

```bash
cp your-document.pdf data/inbox/     # hoặc .docx / .txt / .md / ảnh
curl -X POST http://localhost:8000/ingest/run
```

> **OCR**: cấu hình qua `OCR_ENABLED` (bật/tắt), `OCR_LANGUAGES` (mặc định `vie+eng`),
> `OCR_DPI` (render PDF scan). Binary `tesseract-ocr` + `poppler-utils` được cài trong
> `Dockerfile` — nhớ **rebuild image** sau khi đổi code.

---

## Test tính năng parse PDF/DOCX & OCR

Tính năng cho phép ingestion tự trích text từ PDF/DOCX (text-based) **và ảnh/PDF scan qua
OCR** (Tesseract). Có 2 cách kiểm thử: unit test (nhanh, không cần Docker) và end-to-end
qua API. Test OCR thực tế xem mục **D**.

Parser trả về `list[str]` (mỗi phần tử là một block text đã chuẩn hóa UTF-8/NFC). Chi tiết
đầy đủ về thay đổi so với bản gốc: xem [docs/parsing_changes.md](docs/parsing_changes.md).

### A. Unit test

```bash
pip install -r requirements.txt          # đã gồm pypdf + python-docx + OCR deps
pip install pytest                        # nếu chưa có
PYTHONPATH=src pytest tests/ -v           # OCR được mock, không cần binary tesseract
```

Kỳ vọng **toàn bộ test PASS**, phủ các trường hợp:

| Test | Kiểm tra |
|---|---|
| `test_parse_pdf_extracts_text` | PDF text-based → `list[str]` chứa nội dung |
| `test_parse_docx_extracts_text` | DOCX → mọi paragraph là phần tử trong list |
| `test_parse_pdf_scanned_ocr_disabled_returns_empty` | PDF scan + OCR tắt → `[]` + warning |
| `test_parse_pdf_scanned_ocr_fallback` | PDF scan + OCR bật → fallback `ocr_pdf` |
| `test_parse_image_returns_ocr_text` / `test_parse_image_empty_returns_empty` | Ảnh → text OCR / `[]` |
| `test_parse_docx_empty_returns_empty_and_warns` | DOCX rỗng → `[]` + warning |
| `test_parse_pdf_corrupt_raises_parsererror` | PDF corrupt → warning + `ParserError` |
| `test_parse_file_dispatch` | Chọn đúng parser theo đuôi `.pdf` / `.docx` / ảnh |
| `test_parse_file_unsupported_extension` | Đuôi lạ → `UnsupportedFormatError` |
| `test_reader_reads_txt_and_docx` | `FolderReader` đọc lẫn TXT + DOCX |
| `test_reader_reads_image_via_ocr` | Ảnh trong folder → OCR → document |
| `test_reader_skips_empty_files_all_formats` | txt/md/pdf-scan/docx rỗng → bỏ qua, không crash |
| `test_reader_records_corrupt_in_skipped` | File corrupt → `reader.skipped`, không crash |
| `test_preview_ingestion` | Xem trước plain text đã parse |
| `tests/test_ocr_service.py` | OCR engine (mock): text / rỗng / thiếu binary → `OCRError` |

> File mẫu PDF/DOCX được sinh tự động khi chạy test (không cần chuẩn bị sẵn).

### B. Xem plain text sau parse (endpoint `/ingest/preview`)

Xem đúng nội dung plain text sẽ nạp vào LLM — **không** gọi Ollama/Qdrant. Endpoint có
**2 chế độ**, phân biệt bằng việc có tham số `source` hay không. **Cả 2 chế độ dùng chung
cho MỌI định dạng** (txt/md/pdf/docx/ảnh) — file scan không cần lệnh riêng, OCR chạy ngầm
phía server.

**Chế độ 1 — LIỆT KÊ mọi file** (không có `source`): dùng để xem có những file nào +
số ký tự trích được (giúp lấy đúng tên file trước khi đọc):

```bash
curl -s 'http://localhost:8000/ingest/preview' \
  | python3 -c "import sys,json; [print(f['source'], '-', f['chars'], 'ký tự') for f in json.load(sys.stdin)['files']]"
```
→ trả JSON `{"files":[...], "skipped":[...]}`.

**Chế độ 2 — ĐỌC plain text 1 file** (có `source=<tên_file>`): **giống hệt nhau cho PDF
thường lẫn PDF scan**, chỉ khác tên file:

```bash
curl -s 'http://localhost:8000/ingest/preview?source=<tên_file>' \
  | python3 -c "import sys,json; print(json.load(sys.stdin)['text'])"
```
→ trả JSON `{"source","chars","text"}`; trường `text` là plain text đã parse (hoặc đã OCR
nếu là scan).

> `| python3 -c "..."` chỉ để **in đẹp tiếng Việt** (decode `\uXXXX` + xuống dòng), **không
> bắt buộc**. Bỏ đi vẫn ra JSON đúng: `curl -s '.../preview?source=<tên_file>'`.

Hoặc test 1 file trực tiếp không cần Docker (chỉ file text-based; PDF scan/ảnh cần binary OCR
nên phải chạy trong container — xem mục **D**):

```bash
PYTHONPATH=src python -c "from app.services.parser_service import parse_file; print(parse_file('data/inbox/vidu.pdf')[:3])"
```

- File text-based → in ra vài block text đầu (`list[str]`).
- File PDF scan / rỗng (khi OCR tắt) → trả `[]` và ghi cảnh báo (WARNING) trong log.

### C. End-to-end qua API `/ingest/run`

```bash
# 1. Thả 1 file PDF/DOCX text-based vào inbox
cp ~/tai_lieu.pdf data/inbox/

# 2. Chạy ingestion (stack phải đang healthy — xem mục "Chạy hệ thống")
curl -X POST http://localhost:8000/ingest/run
```

Kết quả trả về phản ánh file đã xử lý:

```json
{
  "status": "completed",
  "files_found": 1,
  "files_processed": 1,
  "total_chunks_upserted": 12,
  "errors": []
}
```

Phân biệt 2 loại "file có vấn đề":

- **File rỗng / PDF scan** (không có text layer): bị **bỏ qua êm**, chỉ ghi cảnh báo
  (WARNING) trong log — **không** xuất hiện trong `errors`. Xem log:
  ```bash
  docker compose logs api | grep WARNING
  ```
- **File corrupt** (đọc không được): xuất hiện trong `errors`, `status` = `partial`,
  các file khác vẫn xử lý tiếp (job không crash):

```json
{
  "status": "partial",
  "files_found": 2,
  "files_processed": 1,
  "errors": [
    {"source": "hong.pdf", "error": "Không đọc được PDF 'hong.pdf': ..."}
  ]
}
```

### D. Test OCR thực tế (ảnh & PDF scan)

OCR **cần binary Tesseract + Poppler**, nên phải chạy trong Docker (đã cài sẵn trong image).
Sau khi đổi code OCR, **bắt buộc rebuild image**.

```bash
# 1. Bật + rebuild image (để đưa code OCR mới vào)
docker compose up --build -d

# 2. Chờ API sẵn sàng
until curl -sf http://localhost:8000/health >/dev/null; do echo "đang chờ API..."; sleep 2; done; echo "API ready"

# 3. Thả ảnh / PDF scan vào inbox
cp ~/anh_co_chu.png data/inbox/          # hoặc file PDF bản scan

# 4. LIỆT KÊ file để lấy đúng tên (chế độ 1 ở mục B)
curl -s 'http://localhost:8000/ingest/preview' \
  | python3 -c "import sys,json; [print(f['source'], '-', f['chars'], 'ký tự') for f in json.load(sys.stdin)['files']]"

# 5. ĐỌC plain text 1 file (chế độ 2 ở mục B) — LỆNH NÀY GIỐNG HỆT với PDF thường,
#    chỉ thay <TÊN_FILE>; OCR chạy tự động phía server nếu là scan
curl -s 'http://localhost:8000/ingest/preview?source=<TÊN_FILE>' \
  | python3 -c "import sys,json; print(json.load(sys.stdin)['text'])"

# 6. Xem log để biết file nào được nhận là scan → chạy OCR
docker compose logs api | grep -iE "OCR|text layer|scan"
```

> Bước 4 và bước 5 là **hai việc độc lập** (liệt kê ≠ đọc 1 file), **không phải** vì scan
> cần thêm lệnh. Với PDF thường bạn cũng dùng đúng bước 5 y hệt.

**Dấu hiệu OCR hoạt động đúng:** file scan (PDF không có text layer) hoặc ảnh trả về
`chars > 0` ở bước 4 — tức Tesseract đã trích được text. Nếu `chars = 0` hoặc file nằm
trong `skipped`, xem log ở bước 6 để biết nguyên nhân (thiếu binary, ảnh trống, v.v.).

**Tinh chỉnh chất lượng OCR (không cần rebuild):** đổi biến trong `.env` rồi nạp lại config.

```bash
# ví dụ: tăng DPI + bật nhị phân hóa + đổi page segmentation mode
#   OCR_DPI=500   OCR_BINARIZE=true   OCR_PSM=6
docker compose up -d          # nạp lại .env, KHÔNG cần --build
```

| Biến | Ý nghĩa khi tinh chỉnh |
|---|---|
| `OCR_DPI` | Cao hơn (400→600) = nét hơn, chính xác hơn nhưng chậm/tốn RAM hơn |
| `OCR_PREPROCESS` | `true` = grayscale + autocontrast (thường nên bật) |
| `OCR_BINARIZE` | `true` cho scan tương phản cao/nền sạch; tắt cho scan mờ |
| `OCR_PSM` | `3` (auto) hợp đa số; `6` khi trang là một khối text đồng nhất |
| `OCR_LANGUAGES` | `vie+eng` cho tài liệu Việt–Anh; bỏ bớt nếu chỉ 1 ngôn ngữ |

> Lưu ý: gõ **đúng tên file** (kể cả đuôi) như hiển thị ở bước 4, nếu không sẽ bị 404
> "không tìm thấy file".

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
├── data/inbox/          # Thả file TXT/MD/PDF/DOCX vào đây để ingest
├── docs/                # Tài liệu bổ sung
├── scripts/
│   ├── bootstrap.sh     # Kiểm tra môi trường trước khi chạy
│   ├── test_health.sh   # Test /health và /ready
│   └── test_ingest.sh   # Test POST /ingest/run
├── tests/               # Unit test (pytest) — gồm parser & reader
├── src/app/
│   ├── api/routes/      # Endpoint definitions
│   ├── clients/         # Qdrant client
│   ├── controllers/     # Business logic
│   ├── services/        # chunking / embedding / reader / parser (PDF·DOCX)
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
| `OCR_ENABLED` | `true` | Bật OCR cho ảnh & PDF scan (`false` = chỉ text-based) |
| `OCR_LANGUAGES` | `vie+eng` | Gói ngôn ngữ Tesseract |
| `OCR_DPI` | `400` | DPI khi render PDF scan → ảnh (cao hơn = chính xác hơn, chậm hơn) |
| `OCR_PREPROCESS` | `true` | Grayscale + autocontrast trước OCR (tăng độ chính xác) |
| `OCR_BINARIZE` | `false` | Nhị phân hóa ảnh (giúp scan tương phản cao, hại scan mờ) |
| `OCR_PSM` | `3` | Tesseract page segmentation mode (3 = auto) |
| `OCR_OEM` | `1` | Tesseract OCR engine (1 = LSTM) |
