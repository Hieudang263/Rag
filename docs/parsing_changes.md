# Parsing PDF/DOCX — Nhật ký thay đổi so với phiên bản gốc

Tài liệu ghi lại toàn bộ phần **implement tính năng parse PDF/DOCX** và mọi thay đổi so
với phiên bản gốc (chỉ hỗ trợ TXT/MD). Gồm 2 giai đoạn: bản đầu và **Revision 2** (chỉnh
cho khớp tiêu chí nghiệm thu).

---

## 1. Mục tiêu

Cho phép pipeline ingestion trích **plain text** từ file **PDF/DOCX text-based** (không
OCR), nối vào đúng luồng `read → chunk → embed → Qdrant` sẵn có. Đáp ứng yêu cầu:

- Dùng **pypdf** (KHÔNG dùng PyPDF2 deprecated) — parse PDF text-based; bắt `PdfReadError`,
  log cảnh báo, skip file lỗi.
- Dùng **python-docx** — flatten heading/bullet/bảng thành text phẳng; trả `list[str]`
  chuẩn hóa UTF-8.
- Xử lý **file rỗng**: không crash job, ghi warning log, trả `[]`, tiếp tục file kế tiếp.
- Kèm cơ chế **xem trước plain text** (endpoint `/ingest/preview`) để kiểm tra nội dung
  sẽ nạp vào LLM.

---

## 2. File THÊM MỚI

| File | Nội dung |
|---|---|
| `src/app/services/parser_service.py` | Module parse: `parse_pdf`, `parse_docx`, `parse_file`; exception `ParserError`, `UnsupportedFormatError` |
| `tests/conftest.py` | Fixtures sinh file mẫu runtime: `sample_pdf`, `scanned_pdf`, `corrupt_pdf`, `sample_docx`, `empty_docx` + hằng dữ liệu kỳ vọng |
| `tests/test_parser_service.py` | Unit test cho parser (7 test) |
| `tests/test_reader_service.py` | Unit test tích hợp reader + preview (4 test) |
| `docs/parsing_changes.md` | Chính tài liệu này |

## 3. File SỬA ĐỔI

| File | Thay đổi |
|---|---|
| `src/app/services/reader_service.py` | Mở rộng đọc `.pdf/.docx` qua parser; xử lý file rỗng/lỗi; thêm `self.skipped`; bỏ nuốt lỗi âm thầm |
| `src/app/controllers/ingest_controller.py` | Gộp `reader.skipped` vào `errors`; sửa `files_found`/`files_processed`; thêm hàm `preview_ingestion()` |
| `src/app/api/routes/ingest.py` | Thêm endpoint `GET /ingest/preview` |
| `requirements.txt` | Thêm `pypdf==5.1.0`, `python-docx==1.1.2` |
| `README.md` | Cập nhật danh sách định dạng + mục test + endpoint preview |

## 4. Thứ đã XÓA / thay thế

Trong quá trình chỉnh sang đúng contract nghiệm thu (Revision 2), các thứ sau của **bản
đầu** đã bị **loại bỏ**:

| Đã xóa | Lý do |
|---|---|
| `class ParsedDocument` (dataclass `text: str, metadata: dict`) | Contract đổi sang trả thẳng `list[str]` |
| `class EmptyDocumentError` | File rỗng không còn là lỗi — nay trả `[]` + warning |
| Trường `metadata` trong `DocumentFile` | Parser không còn trả metadata; doc_id/versioning thuộc task Sprint 3 riêng |
| Việc parser **raise** khi file rỗng | Thay bằng trả `[]` + `logging.warning` (job không dừng) |
| `except Exception` chung khi đọc PDF | Thay bằng bắt **`pypdf.errors.PdfReadError`** cụ thể |

---

## 5. Contract của parser (bản hiện tại)

```python
from app.services.parser_service import parse_file, ParserError, UnsupportedFormatError

parse_file("a.pdf")   # -> list[str]  (mỗi phần tử = text 1 trang, NFC-normalized)
parse_file("a.docx")  # -> list[str]  (mỗi phần tử = 1 paragraph / cell bảng)
```

| Tình huống | Hành vi |
|---|---|
| File text-based hợp lệ | Trả `list[str]` (đã chuẩn hóa NFC, bỏ block rỗng) |
| PDF scan / file không có text | Ghi `WARNING` log, trả `[]` (KHÔNG raise) |
| PDF corrupt (`PdfReadError`) / DOCX hỏng | Ghi `WARNING` log, raise `ParserError` |
| Đuôi file không hỗ trợ | Raise `UnsupportedFormatError` |

**Tích hợp trong `FolderReader.read_all()`:**
- `.txt/.md`: đọc UTF-8 + NFC; rỗng → warning + bỏ qua.
- `.pdf/.docx`: `content = "\n".join(parse_file(path))`; `[]` → bỏ qua.
- `ParserError` → ghi vào `reader.skipped` (`{"source", "error"}`), tiếp tục file kế.
- `run_ingestion()` gộp `reader.skipped` vào `errors[]` của response `/ingest/run`.

---

## 6. Endpoint mới — xem plain text sau parse

`GET /ingest/preview` — xem nội dung plain text sẽ nạp vào chunk → embed → LLM (không gọi
Ollama/Qdrant).

```bash
curl 'http://localhost:8000/ingest/preview'                    # liệt kê + snippet mọi file
curl 'http://localhost:8000/ingest/preview?source=a.pdf'       # full text 1 file
curl 'http://localhost:8000/ingest/preview?max_chars=1000'     # chỉnh độ dài snippet
```

Response (không `source`):
```json
{
  "files": [
    {"source": "a.pdf",  "chars": 5321, "preview": "BÁO CÁO..."},
    {"source": "b.docx", "chars": 842,  "preview": "HỢP ĐỒNG..."}
  ],
  "skipped": [{"source": "hong.pdf", "error": "Không đọc được PDF ..."}]
}
```

---

## 7. Tests (11 test, đều PASS)

| Test | Kiểm tra |
|---|---|
| `test_parse_pdf_extracts_text` | PDF text-based → `list[str]` chứa nội dung |
| `test_parse_docx_extracts_text` | DOCX → mọi paragraph là phần tử trong list |
| `test_parse_pdf_scanned_returns_empty_and_warns` | PDF scan → `[]` + WARNING (không raise) |
| `test_parse_docx_empty_returns_empty_and_warns` | DOCX rỗng → `[]` + WARNING |
| `test_parse_pdf_corrupt_raises_parsererror` | PDF corrupt → WARNING + `ParserError` |
| `test_parse_file_dispatch` | Route đúng theo đuôi `.pdf`/`.docx` |
| `test_parse_file_unsupported_extension` | Đuôi lạ → `UnsupportedFormatError` |
| `test_reader_reads_txt_and_docx` | Reader đọc lẫn TXT + DOCX |
| `test_reader_skips_empty_files_all_formats` | txt/md/pdf-scan/docx rỗng → bỏ qua, không crash, có WARNING |
| `test_reader_records_corrupt_in_skipped` | File corrupt → `reader.skipped`, không crash |
| `test_preview_ingestion` | `preview_ingestion` trả plain text đúng |

File mẫu (PDF/DOCX) được **sinh tự động lúc chạy test** (không commit binary).

---

## 8. Dependencies thêm

```
pypdf==5.1.0
python-docx==1.1.2
```

> Sau khi sửa code, phải **rebuild image** (`docker compose up --build`) vì `Dockerfile`
> `COPY src/app` và `poetry install` diễn ra lúc build; compose chỉ mount `data/inbox`.

---

## 9. Cách nghiệm thu nhanh

```bash
# Unit test (không cần Docker)
PYTHONPATH=src pytest tests/test_parser_service.py tests/test_reader_service.py -v

# End-to-end
docker compose up --build -d
cp tai_lieu.pdf data/inbox/
curl 'http://localhost:8000/ingest/preview'         # xem plain text trích ra
curl -X POST http://localhost:8000/ingest/run       # ingest thật
docker compose logs api | grep WARNING              # thấy cảnh báo file rỗng/scan
```

---

# 10. OCR — parse ảnh & PDF scan (bổ sung)

Mở rộng parser để trích text từ **file ảnh** (`.png/.jpg/.jpeg/.tiff/.bmp`) và **PDF bản
scan** (không có text layer) bằng **Tesseract** (`pytesseract`). Giữ nguyên contract
`list[str]` nên luồng `read → chunk → embed → Qdrant` không đổi.

## 10.1. Engine & luồng

- **Tesseract** qua `pytesseract` (OCR), **Pillow** (mở ảnh), **pdf2image** (render trang
  PDF → ảnh, cần `poppler`).
- **PDF scan**: `parse_pdf` khi không trích được text layer → nếu `OCR_ENABLED` bật thì
  fallback `ocr_service.ocr_pdf` (render từng trang → OCR); nếu tắt → `[]` như trước.
- **Ảnh**: thêm `parse_image` → `ocr_service.ocr_image`.
- Import `pytesseract`/`PIL`/`pdf2image` được **bảo vệ** (try/except); thiếu package/binary
  → raise `OCRError` (kế thừa `ParserError`) để `FolderReader` ghi vào `skipped`, không crash.
- **Tương thích pipeline async**: sau khi merge `develop` (ingestion chuyển sang Celery),
  OCR vẫn chạy nguyên vẹn vì Celery task `ingest_task` gọi `FolderReader.read_all()` →
  `parse_file` → OCR như cũ. Không cần sửa gì ở tầng OCR.

## 10.2. File THÊM MỚI / SỬA ĐỔI

| File | Thay đổi |
|---|---|
| `src/app/services/ocr_service.py` (MỚI) | `ocr_image`, `ocr_pdf`, `OCRError`, `_preprocess`; guarded import tesseract/PIL(ImageOps)/pdf2image; truyền `config` (`--oem/--psm/preserve_interword_spaces`) cho Tesseract |
| `tests/test_ocr_service.py` (MỚI) | Unit test OCR (mock engine): text, rỗng, thiếu binary, `_preprocess` grayscale/tắt |
| `src/app/services/parser_service.py` | Thêm `parse_image`, `IMAGE_EXTENSIONS`; PDF scan fallback OCR; dispatch ảnh trong `parse_file` |
| `src/app/services/reader_service.py` | Thêm `IMAGE_EXTENSIONS` vào `PARSED_EXTENSIONS` |
| `src/app/core/config.py` + `.env`/`.env.example` | Thêm `OCR_ENABLED`, `OCR_LANGUAGES`, `OCR_DPI=400`, `OCR_PREPROCESS`, `OCR_BINARIZE`, `OCR_PSM`, `OCR_OEM` |
| `Dockerfile` | `apt-get install tesseract-ocr tesseract-ocr-vie tesseract-ocr-eng poppler-utils` |
| `requirements.txt` | Thêm `pytesseract`, `pillow`, `pdf2image` |
| `tests/conftest.py` | Fixture `sample_image` (ảnh PNG thật tạo bằng Pillow) |
| `README.md` | Bảng định dạng hỗ trợ + biến môi trường OCR + mục "D. Test OCR thực tế" |

## 10.3. Bảng hành vi OCR

| Tình huống | Hành vi |
|---|---|
| Ảnh có chữ | `parse_image` → `["<text OCR>"]` |
| Ảnh không có chữ | `[]` + WARNING (không raise) |
| PDF scan, `OCR_ENABLED=true` | Fallback OCR từng trang → `list[str]` |
| PDF scan, `OCR_ENABLED=false` | `[]` + WARNING (hành vi cũ) |
| Thiếu binary tesseract/poppler | `OCRError` → `reader.skipped` (không crash) |

## 10.4. Biến môi trường

```
OCR_ENABLED=true       # false để tắt OCR, quay về text-based
OCR_LANGUAGES=vie+eng  # gói ngôn ngữ tesseract
OCR_DPI=400            # DPI khi render PDF scan → ảnh (400 chính xác hơn 300)
OCR_PREPROCESS=true    # grayscale + autocontrast trước OCR (tăng độ chính xác)
OCR_BINARIZE=false     # nhị phân hóa ảnh (giúp scan tương phản cao, hại scan mờ)
OCR_PSM=3              # Tesseract page segmentation mode (3 = auto)
OCR_OEM=1              # Tesseract OCR engine (1 = LSTM)
```

## 10.5. Cải thiện chất lượng OCR (tinh chỉnh)

`ocr_service._ocr_pil_image` tiền xử lý ảnh (`_preprocess`) và truyền `config` cho Tesseract
trước khi nhận diện:

- `_preprocess`: `grayscale → autocontrast` (nếu `OCR_PREPROCESS`), tùy chọn nhị phân hóa
  ngưỡng 180 (nếu `OCR_BINARIZE`).
- `config = "--oem {OCR_OEM} --psm {OCR_PSM} -c preserve_interword_spaces=1"`.

**Kết quả kiểm chứng** (file scan tiếng Việt, so trên cùng 1 trang):

| Cấu hình | Lỗi dấu tiêu biểu |
|---|---|
| 300 DPI, không preprocess (bản đầu) | `dam bảo`, `cham điểm` ❌ |
| **400 DPI + grayscale + autocontrast** | `đảm bảo`, `chấm điểm`, `đầy đủ`, `kiến thức` ✓ |

> Đánh đổi: 400 DPI + preprocess **chậm hơn & tốn RAM hơn ~1.5–2×** so với 300. Chỉnh
> `OCR_DPI`/`OCR_PREPROCESS`/`OCR_BINARIZE`/`OCR_PSM` qua `.env` để cân bằng chất lượng ↔ tốc độ.

## 10.6. Nghiệm thu

```bash
PYTHONPATH=src pytest tests/ -v      # toàn bộ unit test (OCR được mock)

docker compose up --build -d          # rebuild để cài tesseract + poppler
cp anh_co_chu.png data/inbox/
curl 'http://localhost:8000/ingest/preview?source=anh_co_chu.png'   # xem text OCR
curl -X POST http://localhost:8000/ingest/run
```

> Sau khi sửa code phải **rebuild image** (binary tesseract/poppler cài lúc build).
