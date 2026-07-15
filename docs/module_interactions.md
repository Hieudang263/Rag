# Tương tác giữa các module

Tài liệu này mô tả **từng luồng xử lý cụ thể**, các hàm gọi nhau như thế nào, và dữ liệu đi qua từng bước ra sao.

---

## Sơ đồ phân lớp tổng thể

```
HTTP Client (curl / browser)
        │  HTTP Request
        ▼
┌─────────────────────────────────────────────┐
│  Middleware  (request_id.py)                │  ← gắn X-Request-ID vào mọi request/response
└─────────────────────────────────────────────┘
        │
        ▼
┌─────────────────────────────────────────────┐
│  Router  (api/router.py)                    │  ← phân phối URL đến đúng route
│    ├── routes/health.py   (/health, /ready) │
│    └── routes/ingest.py   (/ingest/*)       │
└─────────────────────────────────────────────┘
        │
        ▼
┌─────────────────────────────────────────────┐
│  Controller  (controllers/)                 │  ← chứa business logic
│    ├── health_controller.py                 │
│    └── ingest_controller.py                 │
└─────────────────────────────────────────────┘
        │
        ▼
┌─────────────────────────────────────────────┐
│  Services / Clients  (services/, clients/)  │  ← thực thi công việc cụ thể
│    ├── reader_service.py   (đọc file)       │
│    ├── chunking_service.py (chia văn bản)   │
│    ├── embedding_service.py (gọi Ollama)    │
│    └── qdrant_client.py   (lưu vector)      │
└─────────────────────────────────────────────┘
        │
        ▼
┌──────────────┐    ┌──────────────┐
│    Qdrant    │    │    Ollama    │   ← external services (chạy trong Docker)
│ (vector DB)  │    │  (LLM local) │
└──────────────┘    └──────────────┘
```

---

## Luồng 1 — Khởi động ứng dụng

**File khởi đầu:** `src/app/main.py`

```python
# main.py
app = FastAPI(...)
app.add_middleware(RequestIdMiddleware)   # 1. đăng ký middleware
app.include_router(api_router)           # 2. gắn tất cả route vào app
```

**Chuỗi gọi khi FastAPI khởi động:**

```
main.py
  └── app.include_router(api_router)
        └── api/router.py :: api_router
              ├── include_router(health_router)   → đăng ký /health, /health/detailed, /ready
              └── include_router(ingest_router)   → đăng ký /ingest/chunk, /ingest/run
```

**Config được đọc 1 lần duy nhất khi import:**

```
core/config.py
  └── settings = Settings()   ← đọc os.getenv() ngay lúc module được import
                                 mọi module khác đều dùng chung singleton này
```

---

## Luồng 2 — Mỗi HTTP Request đến

Trước khi đến bất kỳ route nào, request **luôn đi qua Middleware trước**.

```
HTTP Request đến
    │
    ▼
RequestIdMiddleware.dispatch(request, call_next)
    │
    ├── 1. Đọc header "X-Request-ID" từ client
    │      nếu không có → tự sinh uuid4()
    │      gán vào request.state.request_id
    │
    ├── 2. response = await call_next(request)   ← gọi route handler thực sự
    │
    └── 3. gắn X-Request-ID vào response.headers
           trả về response cho client
```

---

## Luồng 3 — Health Check (`GET /health`)

**Mục đích:** kiểm tra nhanh xem service còn sống không (liveness probe).

```
GET /health
    │
    ▼
routes/health.py :: health()
    │
    └── health_controller.get_liveness()
              │
              └── return {"status": "ok"}   ← không gọi service nào, chỉ trả về ngay
```

---

## Luồng 4 — Readiness Check (`GET /ready`)

**Mục đích:** kiểm tra xem Qdrant + Ollama + model đã sẵn sàng chưa.
Docker dùng endpoint này để biết container có thể nhận traffic chưa.

```
GET /ready
    │
    ▼
routes/health.py :: ready()
    │
    └── health_controller.get_readiness(config=settings)
              │
              ├── _check_http(qdrant_url + "/healthz")
              │       └── urllib.urlopen(url, timeout=3)
              │           trả về (ok: bool, message: str, body)
              │
              ├── _check_http(ollama_url + "/api/tags")
              │       └── urllib.urlopen(url, timeout=3)
              │           trả về (ok, message, payload_json)
              │
              ├── _ollama_model_available(payload, settings.ollama_llm_model)
              │           kiểm tra model sinh text có trong list không
              │           ví dụ: "llama3.2" khớp "llama3.2:latest"
              │
              ├── _ollama_model_available(payload, settings.ollama_embed_model)
              │           kiểm tra model nhúng có trong list không
              │           ví dụ: "nomic-embed-text" khớp "nomic-embed-text:latest"
              │
              └── trả về dict:
                  {
                    "status": "ok" | "degraded",
                    "checks": { qdrant: {...}, ollama: {...}, model: {...} },
                    "config": { ...toàn bộ settings... }
                  }

Nếu status != "ok" → route trả về HTTP 503
```

---

## Luồng 5 — Chunking API (`POST /ingest/chunk`)

**Mục đích:** client gửi 1 đoạn văn bản, server trả về danh sách chunk.
Không gọi Ollama hay Qdrant — thuần xử lý text.

```
POST /ingest/chunk
Body: { "text": "...", "source": "doc.txt", "chunk_size": 300, "chunk_overlap": 30 }
    │
    ▼
routes/ingest.py :: chunk_document(body: ChunkRequest)
    │
    │  [FastAPI tự động validate body qua Pydantic trước khi gọi hàm]
    │  schemas/chunking.py :: ChunkRequest
    │    ├── kiểm tra text không rỗng (min_length=1)
    │    ├── kiểm tra chunk_size > 0 (nếu có)
    │    ├── kiểm tra chunk_overlap >= 0 (nếu có)
    │    └── @model_validator: overlap < size (nếu cả hai được truyền)
    │
    └── ingest_controller.chunk_text(request)
              │
              ├── 1. Xác định effective_chunk_size:
              │       request.chunk_size nếu có, không thì settings.chunk_size
              │       effective_chunk_overlap tương tự
              │
              ├── 2. Chunker(chunk_size, chunk_overlap)
              │       └── LangChainMultiChunker(chunk_size, chunk_overlap, strategy)
              │               └── khởi tạo splitter tương ứng với strategy:
              │                   "fixed"    → CharacterTextSplitter(separator="")
              │                   "semantic" → NLTKTextSplitter
              │                   "recursive"→ RecursiveCharacterTextSplitter(
              │                                  separators=["\n\n","\n",". "," "])
              │
              ├── 3. chunker.split(text, source)
              │       │
              │       └── LangChainMultiChunker.split(text, source)
              │               ├── splitter.split_text(text.strip())
              │               │     → trả về list[str] (các đoạn text thô)
              │               └── bọc mỗi đoạn vào Document(page_content, metadata)
              │                     → trả về list[Document]
              │
              │       [Chunker wrapper tính thêm char_start, char_end]
              │       ├── duyệt list[Document]
              │       ├── text.find(chunk_text, search_start) → tìm vị trí trong text gốc
              │       └── trả về SplitResult { source, chunk_size, total_chunks, chunks: [ChunkData] }
              │
              ├── 4. Chuyển SplitResult → ChunkResponse (Pydantic)
              │       list[ChunkData] → list[ChunkItem]
              │
              └── 5. FastAPI serialize ChunkResponse → JSON → HTTP 200

Response:
{
  "source": "doc.txt",
  "chunk_size": 300,
  "chunk_overlap": 30,
  "total_chunks": 4,
  "chunks": [
    { "index": 0, "text": "...", "size": 287, "char_start": 0, "char_end": 287 },
    ...
  ]
}
```

---

## Luồng 6 — Ingestion đầy đủ (`POST /ingest/run`)

**Mục đích:** đọc toàn bộ file từ thư mục, chunk, tạo embedding, lưu vào Qdrant.
Đây là luồng chính và phức tạp nhất của dự án.

```
POST /ingest/run
    │
    ▼
routes/ingest.py :: ingest_run()
    │
    └── ingest_controller.run_ingestion()
              │
              ├── Khởi tạo 3 phụ thuộc:
              │     reader   = FolderReader(settings.ingest_folder)
              │     embedder = OllamaEmbedder()
              │     client   = QdrantClient()
              │
              ├── ── BƯỚC 1: ĐỌC FILE ──────────────────────────────────
              │   reader.read_all()
              │     └── Path(folder).rglob("*")   ← quét đệ quy thư mục
              │           duyệt từng path:
              │             - bỏ qua nếu không phải .txt / .md
              │             - path.read_text(encoding="utf-8")
              │             - bọc vào DocumentFile { source, content }
              │         trả về list[DocumentFile]
              │
              ├── ── BƯỚC 2: ĐẢM BẢO COLLECTION TỒN TẠI ───────────────
              │   client.ensure_collection()
              │     └── _request("GET", "/collections/documents")
              │           nếu HTTP 404 → _request("PUT", "/collections/documents",
              │                            { vectors: { size: 768, distance: "Cosine" } })
              │           nếu đã tồn tại → không làm gì (idempotent)
              │
              ├── ── BƯỚC 3: XỬ LÝ TỪNG FILE (vòng lặp) ───────────────
              │   for doc_file in files:
              │     │
              │     ├── 3a. CHUNK
              │     │   chunker = Chunker(chunk_size, chunk_overlap, strategy)
              │     │   split_result = chunker.split(doc_file.content, source=doc_file.source)
              │     │     → trả về SplitResult chứa list[ChunkData]
              │     │
              │     ├── 3b. EMBED từng chunk
              │     │   for chunk in split_result.chunks:
              │     │     vector = embedder.embed(chunk.text)
              │     │       └── OllamaEmbedder.embed(text)
              │     │             ├── json.dumps({"model": "nomic-embed-text", "prompt": text})
              │     │             │
              │     │             └── trả về data["embedding"]  →  list[float] (768 chiều)
              │     │
              │     │     points.append(QdrantPoint(
              │     │       id      = make_point_id(source, chunk.index),
              │     │                   └── uuid5(NAMESPACE_URL, "source:0")
              │     │                       → UUID deterministic, upsert lại cùng file
              │     │                         sẽ ghi đè thay vì tạo bản sao
              │     │       vector  = vector,           # list[float]
              │     │       payload = {
              │     │         "source": ...,
              │     │         "chunk_index": ...,
              │     │         "text": ...,
              │     │         "char_start": ...,
              │     │         "char_end": ...
              │     │       }
              │     │     ))
              │     │
              │     └── 3c. UPSERT batch lên Qdrant
              │         client.upsert(points)
              │           └── _request("PUT",
              │                 "/collections/documents/points",
              │                 { "points": [{id, vector, payload}, ...] })
              │                   → urllib.urlopen(...)
              │
              └── ── BƯỚC 4: TRẢ VỀ KẾT QUẢ ────────────────────────────
                  {
                    "status": "completed" | "partial",
                    "files_found": 2,
                    "files_processed": 2,
                    "total_chunks_upserted": 47,
                    "elapsed_ms": 12450.5,
                    "errors": []
                  }
```

---

## Dependency graph — module nào phụ thuộc vào module nào

```
main.py
  ├── api/router.py
  │     ├── api/routes/health.py
  │     │     └── controllers/health_controller.py
  │     │           └── core/config.py (settings)
  │     └── api/routes/ingest.py
  │           ├── controllers/ingest_controller.py
  │           │     ├── core/config.py (settings)
  │           │     ├── services/reader_service.py       (không phụ thuộc gì thêm)
  │           │     ├── services/chunking_service.py     → langchain_text_splitters
  │           │     ├── services/embedding_service.py    → urllib → Ollama HTTP
  │           │     └── clients/qdrant_client.py         → urllib → Qdrant HTTP
  │           └── schemas/chunking.py                    → pydantic
  └── middleware/request_id.py                           → starlette
```

---

## Quy tắc thiết kế quan trọng trong dự án

| Quy tắc | Biểu hiện trong code |
|---------|----------------------|
| **Config tập trung** | Mọi module đọc `from app.core.config import settings`, không hardcode URL |
| **Idempotent upsert** | `uuid5(source + chunk_index)` → chạy `/ingest/run` nhiều lần không tạo bản ghi trùng |
| **Không dùng SDK của Qdrant** | Dùng `urllib` trực tiếp để giảm dependency ngoài |
| **Lỗi không crash toàn bộ** | `reader_service`: lỗi 1 file → bỏ qua, tiếp tục file khác; `ingest_controller`: lỗi 1 file → ghi vào `errors[]`, tiếp tục |
| **Strategy pattern cho chunking** | `chunk_strategy` env var quyết định dùng `fixed` / `semantic` / `recursive` |
| **Separation of concerns** | Route chỉ nhận request → gọi controller; Controller điều phối logic; Service/Client làm việc thực tế |
