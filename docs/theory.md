# Tổng hợp Lý thuyết — Document Ingestion Pipeline

Tài liệu **lý thuyết duy nhất** của dự án: gom toàn bộ phần giải thích nguyên lý các module vào một chỗ để tránh trùng lặp. Phần **cách chạy / kiểm thử** không nằm ở đây — xem [how_to_run.md](how_to_run.md).

> [!NOTE]
> Ba chủ đề có tài liệu chuyên sâu riêng (không lặp lại ở đây, chỉ tóm tắt + link):
> - Parsing & OCR → [parsing_ocr_theory.md](parsing_ocr_theory.md)
> - Async Jobs / Celery → [async_jobs_celery_theory.md](async_jobs_celery_theory.md)
> - Demo guide → *(tài liệu demo riêng)*

## Mục lục

| # | Chủ đề | Nội dung |
| --- | --- | --- |
| 1 | [Chunking](#1-chunking) | Chia nhỏ văn bản cho RAG (LangChain) |
| 2 | [Document Identity & Incremental](#2-document-identity--incremental-indexing) | Nhận dạng file bằng sha256, chống trùng |
| 3 | [Job System & Async](#3-job-system--async-tóm-tắt) | Trạng thái tác vụ (tóm tắt + link) |
| 4 | [Parsing & OCR](#4-parsing--ocr-tóm-tắt) | Trích plain text (tóm tắt + link) |

Mỗi mục theo cùng một khung: **Lý thuyết → Kiến trúc mã nguồn → (link) Cách chạy test**.

---

## 1. Chunking

### 1.1 Lý thuyết: vì sao cần Chunking

Trong hệ thống **RAG**, chunking là bước chia một tài liệu lớn thành các đoạn nhỏ (**chunk**) trước khi embedding và lưu vào Qdrant. Lý do:

1. **Giới hạn context của mô hình embedding** — model chỉ nhận tối đa một số token; tài liệu quá dài sẽ bị cắt cụt (truncate).
2. **Độ chính xác của vector** — một đoạn ngắn tập trung một ý → vector "sạch" hơn; đoạn dài trộn nhiều chủ đề làm loãng vector, giảm chất lượng semantic search.
3. **Giới hạn context của LLM** — khi trả lời, chỉ nhét các chunk liên quan nhất vào prompt; chunk quá to chiếm hết context và tốn token vô ích.

### 1.2 Chiến lược Recursive Character Splitting

Dự án dùng **LangChain** (`langchain_text_splitters`) với chiến lược mặc định là **`RecursiveCharacterTextSplitter`**: thay vì cắt cứng theo số ký tự (dễ đứt đôi từ/câu), nó thử tách theo danh sách **separator** ưu tiên giảm dần:

```python
separators = ["\n\n", "\n", ". ", " "]
```

Thuật toán đệ quy: thử tách theo đoạn (`\n\n`) trước; đoạn nào vẫn dài hơn `chunk_size` thì tách theo dòng (`\n`), rồi câu (`. `), rồi từ (` `). Sau đó gộp lại sao cho mỗi chunk gần sát `chunk_size`, với **overlap** ở ranh giới để giữ ngữ cảnh chuyển tiếp.

Hai tham số chính (đọc từ `.env` qua `Settings`):
- **`CHUNK_SIZE`** — số ký tự tối đa mỗi chunk (mặc định `1000`).
- **`CHUNK_OVERLAP`** — số ký tự trùng giữa 2 chunk liền kề (mặc định `150`).

> [!NOTE]
> Ngoài `recursive`, module còn hỗ trợ `strategy="fixed"` (`CharacterTextSplitter`, cắt cứng theo ký tự) và `strategy="semantic"` (`NLTKTextSplitter`, cắt theo câu; lỗi NLTK thì tự fallback về recursive). Chọn qua biến `CHUNK_STRATEGY`.

### 1.3 Kiến trúc mã nguồn

Module: [`src/app/services/chunking_service.py`](../src/app/services/chunking_service.py)

- **`LangChainMultiChunker`** — chọn splitter theo `strategy`; validate tham số (`chunk_size > 0`, `chunk_overlap >= 0`, `chunk_overlap < chunk_size`). Tích hợp sẵn bộ lọc `clean_extracted_text` để dọn dẹp văn bản thô (chuẩn hóa xuống dòng, loại bỏ khoảng trắng rác) trước khi băm.
- **`Chunker`** — wrapper trả kết quả có cấu trúc; sau khi tách còn **tracking toạ độ** `char_start`/`char_end` của mỗi chunk trong văn bản gốc (phục vụ highlight trên UI sau này).
- **`ChunkData`** (dataclass) — `index`, `text`, `size`, `char_start`, `char_end`.
- **`SplitResult`** (dataclass) — `source`, `chunk_size`, `chunk_overlap`, `total_chunks`, `chunks[]`.
- **`make_chunker_from_settings()`** — khởi tạo `Chunker` từ cấu hình `.env`.

### 1.4 Text Normalization (Làm sạch văn bản)
Bản thân việc Parsing PDF thường để lại nhiều "rác" (ví dụ: chuỗi bị ngắt bởi nhiều ký tự `\n` riêng lẻ, dư khoảng trắng giữa các dấu câu, hoặc tab lẫn lộn). Hệ thống tích hợp một hàm Text Normalization bằng Regex (trong `src/app/services/text_processor.py`) chạy ngay trước Chunking để:
- Hợp nhất các từ bị gãy dòng không mong muốn.
- Chỉ giữ lại các ngắt đoạn lớn (`\n\n`) thực sự có ý nghĩa phân chia ngữ cảnh.
- Cải thiện mật độ ngữ nghĩa (semantic density) của vector nhúng.

➡️ Chạy test module này: xem [how_to_run.md → Chunking](how_to_run.md#chunking).

---

## 2. Document Identity & Incremental Indexing

### 2.1 Lý thuyết: nhận dạng file để chống trùng

Yêu cầu **incremental + idempotent**: ingest lại cùng một nội dung **không** được sinh vector trùng; file **không đổi** thì **skip**; file **đổi nội dung** thì re-index. Muốn vậy phải **nhận dạng file theo NỘI DUNG**, không theo tên.

Công cụ là **hàm băm sha256**: đọc toàn bộ byte nội dung → ra một chuỗi hash cố định. Hai file **khác tên nhưng cùng nội dung** → **cùng** hash; file bị sửa một ký tự → hash **khác** hẳn. Nhờ đó phát hiện trùng/đổi mà không cần so sánh từng byte.

> [!TIP]
> Để tránh nạp cả file lớn vào RAM, hash được tính **theo từng khối 8KB** (streaming) thay vì đọc một lần.

### 2.2 Kiến trúc mã nguồn

Module: [`src/app/services/identity_service.py`](../src/app/services/identity_service.py)

- **`compute_file_identity(path)`** trả về dict:
  - `content_hash` — sha256 của **nội dung** file (đọc theo khối 8KB).
  - `original_filename` — tên file gốc.
  - `file_size_bytes` — kích thước.
  - `last_modified` — thời điểm sửa cuối (ISO8601, UTC).

Ngoài ra, tính **idempotent** ở tầng ghi Qdrant được đảm bảo bằng **Deterministic Point ID**: ID của mỗi điểm vector sinh xác định từ `source + chunk_index` (`make_point_id` trong [`qdrant_client.py`](../src/app/clients/qdrant_client.py)) — upsert lại cùng file sẽ **ghi đè** đúng điểm cũ thay vì tạo bản trùng.

➡️ Chạy test module này: xem [how_to_run.md → Identity](how_to_run.md#identity--incremental).

---

## 3. Job System & Async (tóm tắt)

Ingestion chạy **bất đồng bộ** qua **Celery + Redis**: `POST /ingest/run` trả `job_id` ngay, worker xử lý nền, client theo dõi qua `GET /jobs/{id}`.

**Trạng thái tác vụ** là máy trạng thái **một chiều**: `queued → running → succeeded | failed`. Trạng thái cuối không quay lại được.

Điểm cần nhớ về **nguồn sự thật của trạng thái job**:

> [!IMPORTANT]
> Lớp đang được hệ thống dùng thật là **`JobStore`** ([`src/app/core/job_store.py`](../src/app/core/job_store.py)) — lưu job dạng **Redis hash** `job:{id}`, chuyển trạng thái **atomic bằng Lua script**, TTL 24h, kèm **Folder Lock** (`SET NX EX`) chống chạy trùng thư mục. Các route `GET/POST /jobs*` và Celery task đều gọi `job_store`.
> Module `services/job_manager.py` là một biến thể **không được nối vào API** — khi sửa logic job, sửa ở `JobStore`.

Chi tiết đầy đủ (Celery architecture, broker, chord fan-out/fan-in, worker lifecycle, retry, Lua state machine, Jobs API) đã có ở tài liệu chuyên sâu:

➡️ **[async_jobs_celery_theory.md](async_jobs_celery_theory.md)**
➡️ Chạy test Job System: xem [how_to_run.md → Job System](how_to_run.md#job-system).

---

## 4. Parsing & OCR (tóm tắt)

Bước `parse` trích **plain text** từ nhiều định dạng, tất cả quy về `list[str]` đã chuẩn hóa **Unicode NFC**:

- **TXT/MD** — decode UTF-8 trực tiếp.
- **PDF text-based** — `pypdf` trích text layer (glyph → Unicode).
- **PDF scan** — không có text layer → **fallback OCR** (poppler render trang → ảnh → Tesseract).
- **DOCX** — `python-docx` đọc XML trong ZIP (paragraph + cell bảng).
- **Ảnh** — OCR qua Tesseract (tiền xử lý → segmentation → LSTM/CTC → mô hình ngôn ngữ).

chi tiết đầy đủ **cơ chế** từng định dạng và pipeline OCR đã có ở tài liệu chuyên sâu:

➡️ **[parsing_ocr_theory.md](parsing_ocr_theory.md)**
➡️ Chạy test Parsing/OCR: xem [how_to_run.md → Parsing & OCR](how_to_run.md#parsing--ocr).

---

## 5. RAG Module & Confidence Guardrail (tóm tắt)

RAG (Retrieval-Augmented Generation) là bước cuối cùng, nơi người dùng đặt câu hỏi và hệ thống dùng Context (từ Qdrant) để hỏi LLM (Ollama).

**1. Context Truncation (Chống tràn Context Window):**
Hệ thống sử dụng thuật toán cắt tỉa (Truncation) duyệt qua các chunk theo thứ tự điểm liên quan. Nó ước tính số lượng token bằng heuristic (`char_count // 4`) để giữ ngữ cảnh gửi đi luôn `<= 3000 tokens`. Việc này tránh lỗi tràn bộ nhớ (Context Overflow) và giảm thời gian xử lý vô ích cho mô hình ngôn ngữ.

**2. Confidence Guardrail (Chốt chặn độ tin cậy):**
Để chống hiện tượng ảo giác (Hallucination) từ mô hình:
- Trích xuất `top_score` từ các chunk.
- Nếu `top_score < RAG_MIN_SCORE` (mặc định `0.65`), hệ thống **chặn đứng** truy vấn, không gọi sang Ollama và lập tức trả về: `"Không tìm thấy thông tin đủ tin cậy..."` kèm `confidence="low"`.
- Việc này giúp tiết kiệm tài nguyên GPU và tăng tốc độ xử lý cho các câu hỏi vô nghĩa.

**3. Connection Pooling (Chống cạn kiệt cổng trên WSL):**
Thay vì liên tục tạo/đóng HTTP Client khiến Bridge Network của WSL bị tràn cổng (Port exhaustion), hệ thống sử dụng **Singleton `HttpClientManager`** (giới hạn max 100 connections). Client này được quản lý qua **FastAPI Lifespan** (Startup/Shutdown events) để đảm bảo mạng luôn ổn định ngay cả dưới tải cao (Stress test).

**4. Kiến trúc Dual-Model (Tách biệt LLM và Embedding):**
Thay vì dùng chung một mô hình ngôn ngữ lớn (Generative LLM) cho cả 2 tác vụ, hệ thống cấu hình tách biệt:
- **Embedding Model (`OLLAMA_EMBED_MODEL`):** Thường sử dụng `nomic-embed-text` (768 chiều). Mô hình này chuyên dụng cho Contrastive Learning, biến văn bản thành vector có mật độ ngữ nghĩa rất cô đặc (high semantic density), tránh tình trạng Asymmetric Semantic Search.
  > **⚠️ Nomic Embed Task Prefixes:** Kiến trúc của Nomic bắt buộc phải có tiền tố (prefix) để phân biệt ngữ cảnh: `"search_document: "` khi nạp dữ liệu vào DB và `"search_query: "` khi người dùng tìm kiếm. Nếu thiếu prefix, mô hình sẽ bị "lost-in-the-middle" và sinh ra vector mất định hướng, gây sai lệch khi tìm kiếm các đoạn văn ở giữa chunk. Hệ thống đã tự động chèn các tiền tố này ngầm bên dưới `embedding_service`.
- **Generative Model (`OLLAMA_LLM_MODEL`):** Thường sử dụng `llama3.2` để chuyên đọc prompt và sinh văn bản tự nhiên, không bị vướng bận chuyện phải tính toán vector.
