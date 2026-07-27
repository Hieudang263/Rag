# Document Ingestion Pipeline with Monitoring

![FastAPI](https://img.shields.io/badge/FastAPI-005571?style=for-the-badge&logo=fastapi)
![Docker](https://img.shields.io/badge/Docker-2496ED?style=for-the-badge&logo=docker&logoColor=white)
![Qdrant](https://img.shields.io/badge/Qdrant-D3365C?style=for-the-badge&logo=qdrant&logoColor=white)
![Celery](https://img.shields.io/badge/Celery-37814A?style=for-the-badge&logo=celery&logoColor=white)
![Redis](https://img.shields.io/badge/Redis-DC382D?style=for-the-badge&logo=redis&logoColor=white)
![Ollama](https://img.shields.io/badge/Ollama-000000?style=for-the-badge&logo=ollama&logoColor=white)

Hệ thống nạp và truy vấn tài liệu (RAG) chạy hoàn toàn local via Docker Compose — parse đa định dạng (TXT/MD/PDF/DOCX/ảnh, có OCR fallback), chunking, embedding qua Ollama, lưu vector vào Qdrant, xử lý bất đồng bộ qua Celery + Redis.

## Mục lục
- [Giới thiệu và Kiến trúc](#giới-thiệu-và-kiến-trúc)
- [Trạng thái triển khai](#trạng-thái-triển-khai)
- [Yêu cầu hệ thống](#yêu-cầu-hệ-thống)
- [Cài đặt và Khởi động nhanh](#cài-đặt-và-khởi-động-nhanh)
- [Hướng dẫn sử dụng](#hướng-dẫn-sử-dụng)
- [Cấu hình hệ thống](#cấu-hình-hệ-thống)
- [Kiểm thử và Validation](#kiểm-thử-và-validation)
- [Cấu trúc thư mục](#cấu-trúc-thư-mục)
- [Quản lý dịch vụ](#quản-lý-dịch-vụ)

---

## Giới thiệu và Kiến trúc

Luồng xử lý một lượt ingestion, từ lúc gọi API đến khi vector nằm trong Qdrant:

```mermaid
flowchart LR
    A["Client"] -->|"POST /ingest/run"| B["FastAPI"]
    B --> C["FolderReader quét data/inbox"]
    C --> D{"Có text layer?"}
    D -->|"Có"| E["Parser (pypdf / python-docx)"]
    D -->|"Không - scan/ảnh, OCR bật"| F["OCR Service (Tesseract)"]
    E --> G["Chunking Service"]
    F --> G
    G --> H["Celery Chord - fan out subtasks"]
    H --> I["Ollama Embedding"]
    I --> J["Qdrant Upsert"]
    H --> K["Callback finalize_ingest_job"]
    K --> L[("Redis - Job Status")]
```

### Kiến trúc và cơ chế nổi bật

* **Celery Fan-out/Fan-in (Chord pattern):** master task tách mỗi file thành một subtask chạy song song (parse → chunk → embed → upsert); khi tất cả subtask xong, Celery tự gọi callback để tổng hợp kết quả.
* **Folder Lock chống double-dispatch:** Redis giữ lock trên `data/inbox` trong lúc job đang chạy — gọi `/ingest/run` lần 2 khi đang xử lý sẽ nhận `409 Conflict` thay vì chạy trùng.
* **Smart Parser + OCR fallback:** ưu tiên đọc text layer (pypdf/python-docx) vì nhanh; nếu rỗng (file scan) và `OCR_ENABLED=true`, tự động chuyển qua Tesseract OCR mà không cần chỉ định thủ công.
* **Missing Result Detection:** callback dedupe kết quả trả về theo tên file và so sánh với tổng số file dự kiến — nếu thiếu kết quả (worker crash giữa chừng) sẽ báo failed thay vì báo thành công ảo.
* **Deterministic Point ID:** ID điểm trong Qdrant sinh từ `MD5(tên file + index chunk)` — ingest lại cùng một file sẽ ghi đè thay vì tạo vector trùng.
* **Tối ưu NLP Tiếng Việt (Unicode Normalization):** Toàn bộ text trích xuất đều được chuẩn hóa về định dạng NFC (`unicodedata.normalize`). Điều này giải quyết triệt để lỗi "mù chữ" của vector database khi gặp các ký tự tiếng Việt dạng tổ hợp (combining characters), tăng độ chính xác khi search.
* **UI-Ready Chunking:** Quá trình cắt chunk (`RecursiveCharacterTextSplitter`) tự động tracking tọa độ start/end (`char_start`, `char_end`) của mỗi chunk, giúp UI frontend sau này dễ dàng highlight (bôi vàng) chính xác đoạn text match khi trả kết quả cho user.

---

## Trạng thái triển khai

Đối chiếu nhanh với yêu cầu đề bài. *(Lưu ý: Bảng này được suy ra từ code hiện có).*

| Nhóm yêu cầu | Trạng thái | Ghi chú |
| --- | --- | --- |
| **A. Document Ingestion (Batch)** | ✅ | Folder-based, hỗ trợ TXT/MD/PDF/DOCX/ảnh + OCR fallback |
| **A. Incremental + Dedup** | 🚧 | Đã dedup theo point ID (MD5 filename + index); chưa thấy sha256 / doc_version / indexed_at |
| **B. Job System (Async)** | 🚧 | Đã async qua Celery + chord; chưa thấy GET `/jobs/{id}`, GET `/jobs?status=`, retry, dry-run |
| **C. Retrieval & RAG** | ❌ | Chưa thấy `/search`, `/rag/ask`, citations |
| **D. Operability** | 🚧 | `/health`, `/ready`, `/health/detailed` đã có; chưa thấy `/metrics/basic`, structured logs + `X-Request-ID` |
| **E. Reliability Drill** | ✅ | Folder Lock + Redis AOF đã demo; readiness báo lỗi khi thiếu model |
| **F. Configuration Management** | 🚧 | `.env` đầy đủ; chưa thấy GET `/config/effective` |
| **G. Basic Security** | ❌ | Chưa thấy API key / upload validation |
| **H. Dev Experience & Testing** | ✅ | `bootstrap.sh`, `test_health.sh`, `test_ingest.sh`, bộ pytest đầy đủ |
| **I. Optional UI** | — | Chưa triển khai (nice-to-have) |

---

## Yêu cầu hệ thống

| Công cụ | Phiên bản tối thiểu | Ghi chú |
| --- | --- | --- |
| **Windows + WSL2** | WSL2 (không phải WSL1) | Bật từ PowerShell: `wsl --set-default-version 2` |
| **Docker Desktop** | 4.x trở lên | Phải bật **WSL Integration** cho distro đang dùng |
| **Git** | bất kỳ | Để clone repo |
| **RAM trống** | ≥ 3 GB | Kiểm tra trước khi chạy |

---

## Cài đặt và Khởi động nhanh

### Cài đặt lần đầu (chỉ làm 1 lần)

**1. Bật WSL Integration trong Docker Desktop**
`Docker Desktop → Settings → Resources → WSL Integration → Bật toggle distro của bạn (Ubuntu/Debian/...) → Apply & Restart`

**2. Clone repo**

```bash
git clone <repo-url>
cd hoibantron-document-ingestion-pipeline-with-monitoring
```

**3. Thêm user vào group docker (tránh phải sudo mỗi lần)**

```bash
sudo usermod -aG docker $USER
```

Sau đó **đóng terminal WSL và mở lại**, hoặc trên Windows chạy `wsl --shutdown` rồi mở lại. Kiểm tra bằng lệnh `groups` (phải thấy "docker" trong danh sách).

**4. Chạy bootstrap**

```bash
bash scripts/bootstrap.sh
```

*Script kiểm tra WSL2 active, Docker daemon chạy và RAM ≥ 3GB. Nếu pass hết thì sẵn sàng.*

**5. Tạo file .env**

```bash
cp .env.example .env
```

*File `.env.example` đã có sẵn giá trị mặc định, copy là dùng được ngay.*

### Khởi động stack

**Bước 1 — Build và khởi động**

```bash
docker compose up --build -d
```

*Lần đầu sẽ pull image Qdrant + Ollama (~vài phút tuỳ mạng).*

**Bước 2 — Pull models cho Ollama**

Vì chúng ta sử dụng kiến trúc Dual-Model, hãy chắc chắn pull cả hai model:
```bash
docker exec -it fpt-ollama ollama pull llama3.2
docker exec -it fpt-ollama ollama pull nomic-embed-text
```

**Bước 3 — Theo dõi trạng thái**

```bash
docker compose ps
```

*Đợi đến khi `fpt-qdrant` và `fpt-ollama` hiện healthy. `fpt-api` sẽ unhealthy ở bước này là bình thường.*

**Bước 3 — Pull model Ollama (chỉ làm 1 lần, ~2 GB)**

```bash
docker exec fpt-ollama ollama pull llama3.2
```

*Kiểm tra lại: `docker exec fpt-ollama ollama list` (phải thấy: llama3.2:latest)*

**Bước 4 — Xác nhận toàn bộ stack healthy**

```bash
docker compose ps # cả 3 service phải là (healthy)
curl http://localhost:8000/ready
# Output kỳ vọng: {"status":"ok", "checks": {"qdrant":{"ok":true}, "ollama":{"ok":true}, "model":{"ok":true}}}
```

*Stack đã sẵn sàng — xem mục Kiểm thử và Validation để chạy smoke test.*

---

## Hướng dẫn sử dụng

### 1. Thêm tài liệu để ingest

Bạn có thể thêm tài liệu bằng cách copy trực tiếp vào thư mục đích **`data/inbox/manual/`** (Host) hoặc gọi API upload **`POST /ingest/upload`** (file upload tự động được lưu vào thư mục đích `data/inbox/manual/` này).

| Định dạng | Cách đọc | Ghi chú |
| --- | --- | --- |
| `.txt`, `.md` | Đọc text trực tiếp | — |
| `.pdf` | Trích text qua `pypdf` | Text-based; **PDF scan** fallback OCR nếu `OCR_ENABLED` |
| `.docx` | Trích text qua `python-docx` | Gồm cả text trong bảng |
| `.png`, `.jpg`, `.jpeg`, `.tiff`, `.bmp` | OCR qua Tesseract | Cần `OCR_ENABLED=true` (mặc định) |

**Cách 1: Upload qua REST API (`POST /ingest/upload`)**
```bash
# Upload file và tự động kích hoạt nạp (tải vào data/inbox/manual/)
curl -X POST -F "files=@your-document.pdf" 'http://localhost:8000/ingest/upload?auto_run=true'
```

**Cách 2: Đặt file thủ công vào thư mục đích (`data/inbox/manual/`)**
```bash
cp your-document.pdf data/inbox/manual/     # hoặc .docx / .txt / .md / ảnh
curl -X POST http://localhost:8000/ingest/run
```

> ⚠️ **Lưu ý OCR:** Cấu hình qua `OCR_ENABLED`, `OCR_LANGUAGES` (mặc định vie+eng), `OCR_DPI` (render PDF scan). Binary tesseract-ocr + poppler-utils được cài trong Dockerfile — **nhớ rebuild image** sau khi đổi code liên quan đến OCR.

### 2. Xem trước nội dung đã parse (`/ingest/preview`)

Xem đúng nội dung plain text sẽ nạp vào LLM — không gọi Ollama/Qdrant. Dùng chung cho MỌI định dạng (txt/md/pdf/docx/ảnh), OCR chạy ngầm phía server nếu cần.

**Chế độ 1 — Liệt kê mọi file (không có `source`):**

```bash
curl -s 'http://localhost:8000/ingest/preview' \
  | python3 -c "import sys,json; [print(f['source'], '-', f['chars'], 'ký tự') for f in json.load(sys.stdin)['files']]"
```

**Chế độ 2 — Đọc plain text 1 file (có `source=<tên_file>`):**

```bash
curl -s 'http://localhost:8000/ingest/preview?source=<tên_file>' \
  | python3 -c "import sys,json; print(json.load(sys.stdin)['text'])"
```

*(Trả về JSON `{"source","chars","text"}`. Chi tiết đầy đủ về parser: xem `docs/parsing_changes.md`)*.

---

## Cấu hình hệ thống

### Biến môi trường quan trọng

| Biến | Mặc định | Ý nghĩa |
| --- | --- | --- |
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

### Tinh chỉnh chất lượng OCR (không cần rebuild)

Đổi biến trong `.env` rồi nạp lại config bằng lệnh `docker compose up -d` (KHÔNG cần `--build`):

* **`OCR_DPI`**: Cao hơn (400→600) = nét hơn, chính xác hơn nhưng chậm/tốn RAM hơn.
* **`OCR_PREPROCESS`**: `true` = grayscale + autocontrast (thường nên bật).
* **`OCR_BINARIZE`**: `true` cho scan tương phản cao/nền sạch; `tắt` cho scan mờ.
* **`OCR_PSM`**: `3` (auto) hợp đa số; `6` khi trang là một khối text đồng nhất.
* **`OCR_LANGUAGES`**: `vie+eng` cho tài liệu Việt–Anh; bỏ bớt nếu chỉ 1 ngôn ngữ.

---

## Kiểm thử và Validation

Smoke test nhanh để xác nhận stack hoạt động đúng sau khi setup:

```bash
# 1. Liveness
curl http://localhost:8000/health

# 2. Readiness (Qdrant + Ollama + model)
curl http://localhost:8000/ready

# 3. Ingestion MVP (đọc data/inbox → embed → upsert Qdrant)
curl -X POST http://localhost:8000/ingest/run
```

> 📘 **Test Chuyên Sâu:** Cách chạy & kiểm thử từng module (unit test pytest, test OCR, smoke test API) được trình bày chi tiết trong file **[docs/how_to_run.md](docs/how_to_run.md)**. Phần lý thuyết các module ở **[docs/theory.md](docs/theory.md)**.

---

## Cấu trúc thư mục

```text
.
├── data/inbox/          # Thả file TXT/MD/PDF/DOCX vào đây để ingest
├── docs/
│   ├── theory.md              # Tổng hợp lý thuyết các module
│   ├── how_to_run.md          # Cách setup + chạy/test từng module
│   ├── parsing_ocr_theory.md  # Cơ chế parsing & OCR (chuyên sâu)
│   ├── async_jobs_celery_theory.md  # Celery/Redis async (chuyên sâu)
│   ├── demo_guide.md          # Kịch bản demo
│   └── parsing_changes.md     # Changelog phần parser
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

## Quản lý dịch vụ

```bash
# Dừng (giữ nguyên data volume)
docker compose down

# Khởi động lại (không build lại)
docker compose up -d

# Xoá toàn bộ kể cả data (phải pull model lại)
docker compose down -v
```
