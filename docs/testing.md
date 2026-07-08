# Tài liệu Kiểm thử (Testing & Validation)

Tài liệu này hướng dẫn chi tiết cách kiểm thử các tính năng cốt lõi của hệ thống, từ Unit Test cho parser, kiểm thử OCR, cho đến các kịch bản kiểm thử cơ chế phân tán (Distributed Architecture).

---

## 1. Test tính năng parse PDF/DOCX & OCR

Tính năng cho phép ingestion tự trích text từ PDF/DOCX (text-based) **và ảnh/PDF scan qua OCR** (Tesseract). Có 2 cách kiểm thử: unit test (nhanh, không cần Docker) và end-to-end qua API. Test OCR thực tế xem mục **D**.

Parser trả về `list[str]` (mỗi phần tử là một block text đã chuẩn hóa UTF-8/NFC). Chi tiết đầy đủ về thay đổi so với bản gốc: xem [parsing_changes.md](parsing_changes.md).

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

Xem đúng nội dung plain text sẽ nạp vào LLM — **không** gọi Ollama/Qdrant. Endpoint có **2 chế độ**, phân biệt bằng việc có tham số `source` hay không. **Cả 2 chế độ dùng chung cho MỌI định dạng** (txt/md/pdf/docx/ảnh) — file scan không cần lệnh riêng, OCR chạy ngầm phía server.

**Chế độ 1 — LIỆT KÊ mọi file** (không có `source`): dùng để xem có những file nào + số ký tự trích được (giúp lấy đúng tên file trước khi đọc):

```bash
curl -s 'http://localhost:8000/ingest/preview' \
  | python3 -c "import sys,json; [print(f['source'], '-', f['chars'], 'ký tự') for f in json.load(sys.stdin)['files']]"
```
→ trả JSON `{"files":[...], "skipped":[...]}`.

**Chế độ 2 — ĐỌC plain text 1 file** (có `source=<tên_file>`): **giống hệt nhau cho PDF thường lẫn PDF scan**, chỉ khác tên file:

```bash
curl -s 'http://localhost:8000/ingest/preview?source=<tên_file>' \
  | python3 -c "import sys,json; print(json.load(sys.stdin)['text'])"
```
→ trả JSON `{"source","chars","text"}`; trường `text` là plain text đã parse (hoặc đã OCR nếu là scan).

> `| python3 -c "..."` chỉ để **in đẹp tiếng Việt** (decode `\uXXXX` + xuống dòng), **không bắt buộc**. Bỏ đi vẫn ra JSON đúng: `curl -s '.../preview?source=<tên_file>'`.

Hoặc test 1 file trực tiếp không cần Docker (chỉ file text-based; PDF scan/ảnh cần binary OCR nên phải chạy trong container — xem mục **D**):

```bash
PYTHONPATH=src python -c "from app.services.parser_service import parse_file; print(parse_file('data/inbox/vidu.pdf')[:3])"
```

- File text-based → in ra vài block text đầu (`list[str]`).
- File PDF scan / rỗng (khi OCR tắt) → trả `[]` và ghi cảnh báo (WARNING) trong log.

### C. End-to-end qua API `/ingest/run`

Có 2 cách để thực hiện test luồng End-to-end:

#### Cách 1: Chạy bằng Script tự động (Khuyên dùng)
Hệ thống đi kèm một script tự động giúp bạn chuẩn bị file mẫu, gửi request, poll trạng thái đến khi hoàn tất và tự dọn dẹp:

```bash
bash scripts/test_e2e_async.sh
```

#### Cách 2: Chạy thủ công từng bước

```bash
# 1. Thả 1 file PDF/DOCX text-based vào inbox
cp ~/tai_lieu.pdf data/inbox/

# 2. Chạy ingestion (stack phải đang healthy)
curl -X POST http://localhost:8000/ingest/run
```

Hệ thống xử lý **bất đồng bộ (asynchronous)** qua Celery, do đó API sẽ trả về ngay lập tức một `job_id` thay vì bắt bạn chờ xử lý xong:

```json
{
  "job_id": "1e182c56-8d75-4550-b2f1-763f538164fe",
  "status": "queued"
}
```

Để xem kết quả xử lý (tiến độ, lỗi, v.v.), bạn lấy `job_id` trên và gọi API trạng thái:

```bash
# 3. Xem kết quả chi tiết của Job
curl http://localhost:8000/jobs/<job_id>
```

Khi Job hoàn thành, kết quả trả về sẽ phản ánh file đã xử lý:

```json
{
  "job_id": "1e182c56-...",
  "status": "succeeded",
  "created_at": "2026-07-07T15:20:00Z",
  "docs_total": 1,
  "docs_processed": 1,
  "docs_failed": 0,
  "error_message": ""
}
```

Phân biệt 2 loại "file có vấn đề":

- **File rỗng / PDF scan** (không có text layer): bị **bỏ qua êm**, chỉ ghi cảnh báo (WARNING) trong log — **không** tính vào `docs_failed`. Xem log:
  ```bash
  docker compose logs api | grep WARNING
  ```
- **File corrupt** (đọc không được): file sẽ bị cộng vào `docs_failed`, `status` của job sẽ chuyển thành `failed` (hoặc có lỗi báo về), các file khác trong thư mục vẫn tiếp tục được xử lý (job không crash toàn bộ):

```json
{
  "job_id": "1e182c56-...",
  "status": "failed",
  "docs_total": 2,
  "docs_processed": 1,
  "docs_failed": 1,
  "error_message": "[{\"file\": \"hong.pdf\", \"error\": \"Không đọc được PDF 'hong.pdf'...\"}]"
}
```

### D. Test OCR thực tế (ảnh & PDF scan)

OCR **cần binary Tesseract + Poppler**, nên phải chạy trong Docker (đã cài sẵn trong image). Sau khi đổi code OCR, **bắt buộc rebuild image**.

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

# 5. ĐỌC plain text 1 file (chế độ 2 ở mục B) — LỆNH NÀY GIỐNG HỆT với PDF thường, chỉ thay <TÊN_FILE>
curl -s 'http://localhost:8000/ingest/preview?source=<TÊN_FILE>' \
  | python3 -c "import sys,json; print(json.load(sys.stdin)['text'])"

# 6. Xem log để biết file nào được nhận là scan → chạy OCR
docker compose logs api | grep -iE "OCR|text layer|scan"
```

> **Dấu hiệu OCR hoạt động đúng:** file scan (PDF không có text layer) hoặc ảnh trả về `chars > 0` ở bước 4 — tức Tesseract đã trích được text. Nếu `chars = 0` hoặc file nằm trong `skipped`, xem log ở bước 6 để biết nguyên nhân.

---

## 2. Test Cơ Chế Phân Tán (Hardening Distributed Architecture)

Hệ thống đã được nâng cấp cơ chế **Folder Lock (chống double-dispatch)**, **Redis Persistence (AOF)**, và **Dedupe/Missing Result Detection** (chống lỗi báo thành công ảo của Chord). 

### A. Kiểm chứng tính năng Folder Lock
Đảm bảo hệ thống sẽ chặn khi có request Ingest đồng thời.

1. Đảm bảo Ollama đã được pull model `llama3.2` và hệ thống đang hoạt động bình thường (không bị lỗi 404).
2. Thả một vài file (hoặc 1 file đủ lớn) vào `data/inbox/`.
3. Mở **Terminal 1** và chạy:
   ```bash
   curl -X POST http://localhost:8000/ingest/run
   ```
4. **Ngay lập tức**, mở **Terminal 2** và chạy lại lệnh tương tự:
   ```bash
   curl -X POST http://localhost:8000/ingest/run
   ```
   **Kỳ vọng:** Terminal 2 sẽ bị chặn lại với lỗi HTTP `409 Conflict` (báo hiệu thư mục đang bị khoá bởi tiến trình Ingest ở Terminal 1).

### B. Kiểm chứng tính năng Redis AOF (Chống mất Job khi sập)
Kiểm tra khả năng phục hồi khi Redis broker gặp sự cố.

1. Gửi request Ingest với số lượng file nhiều.
2. Ngay khi Celery worker đang xử lý (xem bằng lệnh `docker logs -f fpt-worker`), chạy lệnh để ngắt Redis: 
   ```bash
   docker stop fpt-redis
   ```
3. Chờ vài giây rồi bật lại: 
   ```bash
   docker start fpt-redis
   ```
4. **Kỳ vọng:** Celery Worker sẽ tự động kết nối lại Redis nhờ có AOF và tiếp tục xử lý các file/chunks đang dang dở trong Queue mà không bị vứt bỏ trạng thái.
