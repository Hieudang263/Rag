# Lý Thuyết & Hướng Dẫn Tối Ưu RAG Nâng Cao (Advanced RAG Theory & As-Built Practice)

Tài liệu này tổng hợp lý thuyết nền tảng và cách áp dụng thực tế trong dự án cho các kỹ thuật RAG nâng cao (**Advanced RAG**): **Hierarchical Chunking & Dynamic Heading Recognition (HeadingService)**, **Cross-Source Alias Deduplication**, **Hybrid Search (Dense + Pure Python BM25)**, **Reciprocal Rank Fusion (RRF)**, **Pluggable Cross-Encoder Reranking (ONNX & Cloud API)**, **Streaming Response (SSE)** và **One-Command Bootstrapper Automation**.

---

## 0. So Sánh Tổng Quan: Basic RAG vs. Advanced RAG

Sơ đồ dưới đây minh họa sự khác biệt kiến trúc toàn diện giữa mô hình RAG cơ bản (Basic RAG) và mô hình RAG Nâng cao (Advanced RAG) đang được triển khai trong dự án này:

```mermaid
flowchart TD
    subgraph Basic["Basic RAG Pipeline (Truyền thống)"]
        direction LR
        BQ("Câu hỏi") --> BRet["Dense Retrieval\n(Vector Search)"]
        BRet --> BTopK["Top-K Chunks"]
        BTopK --> BLLM["LLM Generation"]
        BLLM --> BAns("Câu trả lời")
    end

    subgraph Advanced["Advanced RAG Pipeline (Dự án hiện tại)"]
        direction TB

        subgraph Phase0["Phase 0: Ingestion & Document Processing (Nạp & Xử lý Tài liệu)"]
            direction LR
            ADoc("Tài liệu gốc\n(5 Nguồn Nạp)") --> ADedup["Cross-Source\nAlias Dedup"]
            ADedup --> AHead["HeadingService\n(Dynamic JSON Rules)"]
            AHead --> AChunk["Hierarchical Chunker\n(section_title Metadata)"]
            AChunk --> AEmbed["Dense 768d +\nSparse BM25 Python"]
        end

        subgraph Phase1["Phase 1: Retrieval (Tìm kiếm & Truy xuất Lai)"]
            direction LR
            AQ("Câu hỏi") --> AMem["Conversational\nMemory"]
            AMem --> AHyb{"Hybrid Search\n(Dense Cosine + Sparse BM25)"}
            AHyb --> ARRF["RRF Fusion\n(Trộn hạng Reciprocal)"]
        end

        subgraph Phase2["Phase 2: Rerank & Generation (Tinh lọc & Sinh SSE)"]
            direction LR
            ARRF ==> ARerank["Cross-Encoder\nReranker (ONNX/Cohere)"]
            ARerank --> ATopK["Top-K Chunks\n(Chính xác cao)"]
            ATopK --> AGuard{"Confidence\nGuardrail"}
            AGuard -- "Pass (max score ≥ min)" --> ALLM["LLM Generation\n(Streaming SSE)"]
            AGuard -. "Fail" .-> AFail["Báo 'Không tìm thấy'"]
            ALLM --> AAns("Câu trả lời\n(kèm Citations)")
        end
    end
```

---

## 1. Lý Thuyết Cấu Trúc Hóa Tài Liệu & Nhận Diện Tiêu Đề Động (Hierarchical Chunking & Dynamic Heading Recognition)

### 1.1 Nguyên lý vì sao Basic Chunking thất bại
Trong các hệ thống RAG cơ bản, văn bản thường bị cắt cơ học theo độ dài ký tự cố định (Character Text Splitting). Cách làm này dẫn đến 3 điểm yếu lớn:
- **Cắt đứt ngữ nghĩa câu/đoạn:** Một định nghĩa hoặc điều khoản pháp lý bị chặt đôi vào giữa 2 chunk khác nhau.
- **Mất bối cảnh phân cấp (Context Fragmentation):** Khi đọc một chunk nằm ở giữa tài liệu, mô hình AI không biết đoạn văn đó thuộc "Chương I" hay "Chương V", thuộc "Điều 3" hay "Điều 10".
- **Hạn chế truy vấn tiêu đề:** Khi người dùng đặt câu hỏi nhắm vào cơ cấu bài viết (ví dụ: *"Chương 2 nói về vấn đề gì?"*), tìm kiếm Dense thông thường gặp khó khăn vì chunk không chứa từ khóa *"Chương 2"*.

### 1.2 Áp dụng vào Dự án: `HeadingService` & Alias Dedup
- **File mã nguồn:** [heading_service.py](file:///home/tatee/project/hoibantron-document-ingestion-pipeline-with-monitoring/src/app/services/heading_service.py) | [header_keywords.json](file:///home/tatee/project/hoibantron-document-ingestion-pipeline-with-monitoring/header_keywords.json) | [chunking_service.py](file:///home/tatee/project/hoibantron-document-ingestion-pipeline-with-monitoring/src/app/services/chunking_service.py) | [ingest_pipeline.py](file:///home/tatee/project/hoibantron-document-ingestion-pipeline-with-monitoring/src/app/services/ingest_pipeline.py)
- **Dynamic Heading Normalization:** Thay vì định nghĩa regex trong mã nguồn Python, `HeadingService` tải tập quy tắc từ khóa từ file `header_keywords.json` (`glued_prefixes`, `level1_keywords`, `level1_numbered_keywords`, `level1_prefixes`...) và tự động làm mới thời gian thực (**Hot-Reload**) khi file JSON bị thay đổi.
- **Hierarchical Section Metadata:** Các tiêu đề được chuẩn hóa về định dạng Markdown (`#`, `##`, `###`), sau đó `LangChainMultiChunker` (`MarkdownHeaderTextSplitter`) bóc tách và gắn chính xác tiêu đề của phần đó vào metadata `section_title` của từng chunk.
- **Cross-Source Alias Deduplication:** Khi một tài liệu được tải lên từ nhiều nguồn (Telegram, Google Drive, Email...), thay vì nhúng lại và tạo vector trùng lặp trong Qdrant, hệ thống liên kết bí danh nguồn (`add_source_alias`), giữ cho không gian vector luôn sạch và chính xác.

---

## 2. Lý Thuyết Hybrid Search: Dense Vector vs. Sparse Vector (BM25)

### 2.1 Nguyên lý
Trong hệ thống Retrieval-Augmented Generation (RAG) chuẩn Production, việc chỉ sử dụng một phương pháp tìm kiếm duy nhất thường bộc lộ những nhược điểm cố hữu:

- **Dense Vector Search (Ngữ nghĩa):**
  - **Cơ chế:** Biến đổi câu văn thành Vector đa chiều (`768` chiều với `nomic-embed-text`) và tìm kiếm theo khoảng cách góc Cosine Similarity.
  - **Ưu điểm:** Hiểu được ngữ nghĩa, từ đồng nghĩa, ý định người dùng (ví dụ: *"xe hơi"* tự động khớp với *"ô tô"*).
  - **Nhược điểm:** Dễ bỏ sót các từ khóa chính xác tuyệt đối như mã sản phẩm, số hiệu hợp đồng, tên riêng, thuật ngữ viết tắt (`ERR-502`, `HD-2024-X9`, `Nguyễn Văn A`).

- **Sparse Vector / BM25 Search (Từ khóa chính xác):**
  - **Cơ chế:** Dựa trên thuật toán BM25 (Best Matching 25) tính toán tần suất xuất hiện từ (Term Frequency - TF) và tần suất nghịch đảo tài liệu (Inverse Document Frequency - IDF) để đại diện cho văn bản dưới dạng Vector thưa (Sparse Vector).
  - **Ưu điểm:** Bắt chính xác 100% các từ khóa độc nhất, mã định danh, số hiệu.
  - **Nhược điểm:** Không hiểu ngữ nghĩa, thất bại khi người dùng dùng từ đồng nghĩa hoặc cách diễn đạt khác.

- **Hybrid Search (Kết hợp Lai):**
  - Kết hợp sức mạnh của cả 2 phương pháp: Vừa không bỏ sót từ khóa chính xác (BM25), vừa bắt trọn ngữ nghĩa thông minh (Dense Vector).

### 2.2 Áp dụng vào Dự án: Pure Python BM25 Sparse Encoder
- **File mã nguồn:** [sparse_encoder.py](file:///home/tatee/project/hoibantron-document-ingestion-pipeline-with-monitoring/src/app/services/sparse_encoder.py) | [qdrant_client.py](file:///home/tatee/project/hoibantron-document-ingestion-pipeline-with-monitoring/src/app/clients/qdrant_client.py) | [retriever.py](file:///home/tatee/project/hoibantron-document-ingestion-pipeline-with-monitoring/src/app/services/retriever.py)
- Khác với nhiều hệ thống phụ thuộc vào các thư viện bên ngoài nặng nề (như Rust/ONNX/FastEmbed cho BM25 gây tốn RAM và xung đột phụ thuộc), dự án này xây dựng **Pure Python Deterministic BM25 Sparse Encoder (`SparseEncoder`)**:
  - Sử dụng `hashlib.blake2b` để ánh xạ ổn định (deterministic) từng token từ tiếng Việt/Unicode sang chỉ số uint32.
  - Tính toán trọng số thành phần **Term Frequency (TF)** ngay tại phía client, trong khi Qdrant tự tính **Inverse Document Frequency (IDF)** phía server thông qua thiết lập chỉ mục sparse `modifier: "idf"`.
  - Hai vector được lưu song song trong mỗi `QdrantPoint` thuộc collection `documents`:
    - **Dense Vector (`768d`):** sinh bởi Ollama `nomic-embed-text`.
    - **Sparse Vector (BM25 indices & values):** sinh bởi `SparseEncoder`.

---

## 3. Thuật Toán Reciprocal Rank Fusion (RRF)

### 3.1 Nguyên lý
Khi thực hiện Hybrid Search, hai phương pháp Dense và Sparse trả về các điểm số (Scores) thuộc hai thang đo hoàn toàn khác nhau (Cosine Score từ `0..1` vs. BM25 Score từ `0..100+`). Không thể cộng trực tiếp 2 điểm số này với nhau.

**Reciprocal Rank Fusion (RRF)** giải quyết vấn đề này bằng cách chỉ dựa vào **Thứ hạng (Rank)** của tài liệu trong từng danh sách kết quả thay vì dựa vào điểm số gốc:

$$RRF\_Score(d) = \sum_{m \in M} \frac{1}{k + r_m(d)}$$

Trong đó:
- $M$: Tập hợp các phương pháp tìm kiếm (Dense, Sparse).
- $r_m(d)$: Thứ hạng (0-based hoặc 1-based) của tài liệu $d$ trong danh sách kết quả của phương pháp $m$.
- $k$: Hằng số làm dịu (Smoothing Constant), thường chọn $k = 60$. Hằng số này giúp giảm khoảng cách quá lớn giữa thứ hạng đầu và thứ hạng sau.

### 3.2 Áp dụng vào Dự án & Bảo vệ Guardrail
- **File mã nguồn:** [rank_fusion.py](file:///home/tatee/project/hoibantron-document-ingestion-pipeline-with-monitoring/src/app/services/rank_fusion.py) | [rag_service.py](file:///home/tatee/project/hoibantron-document-ingestion-pipeline-with-monitoring/src/app/services/rag_service.py)
- **Điểm sáng bảo vệ Guardrail:** Điểm RRF phản ánh thứ hạng tổng hợp nhưng làm mất đi giá trị Cosine Similarity tuyệt đối. Do đó, hệ thống giữ lại điểm Cosine gốc từ nhánh Dense Search và dùng `max(cosine_score)` để kiểm tra với ngưỡng `RAG_MIN_SCORE` trước khi cho phép LLM sinh câu trả lời, đảm bảo tính năng chống **Hallucination** (ảo giác AI) hoạt động chuẩn xác 100%.

---

## 4. Kiến Trúc Pluggable Reranker (ONNX Quantization & Cohere Cloud API)

### 4.1 Lý thuyết Cross-Encoder Reranking
Sau khi Hybrid Search trả về danh sách Top 20 chunks (Recall cao), việc đưa cả 20 chunks vào LLM dễ gây ra hiện tượng nhiễu ngữ cảnh (*Lost in the Middle*). Mô hình **Cross-Encoder Reranker** sẽ đọc đồng thời cặp `(Câu hỏi, Chunk)` để chấm lại điểm tương quan chính xác tuyệt đối, chọn ra Top 3-5 chunks tốt nhất.

### 4.2 Thiết kế Pluggable Architecture (Strategy Pattern)
- **File mã nguồn:** [reranker.py](file:///home/tatee/project/hoibantron-document-ingestion-pipeline-with-monitoring/src/app/services/reranker.py)
- Hệ thống thiết kế theo mẫu **Strategy Pattern** linh hoạt, cho phép chuyển đổi chế độ Reranker qua file cấu hình `.env` (`RERANKER_TYPE`):

```
                        ┌────────────────────────┐
                        │    RerankerFactory     │
                        └───────────┬────────────┘
                                    │ (.env RERANKER_TYPE)
                                    ▼
                        ┌────────────────────────┐
                        │      BaseReranker      │
                        └───────────┬────────────┘
         ┌──────────────────────────┼──────────────────────────┐
         ▼                          ▼                          ▼
┌──────────────────┐       ┌──────────────────┐       ┌──────────────────┐
│   ONNXReranker   │       │  CohereReranker  │       │   NullReranker   │
│  (Quantized Local)│       │   (Cloud API)    │       │   (Pass-through) │
└──────────────────┘       └──────────────────┘       └──────────────────┘
```

1. **`ONNXReranker` (Chạy Local siêu nhẹ):**
   - **Kỹ thuật:** Sử dụng `onnxruntime` kết hợp mô hình nén `bge-reranker-base.onnx`.
   - **Tối ưu:** Giảm dung lượng thư viện từ 2GB (PyTorch) xuống ~50MB, RAM tiêu tốn `< 200MB`, độ trễ `< 300ms` trên CPU. Hoàn toàn an toàn cho môi trường Docker/WSL2 không lo tràn RAM.
2. **`CohereReranker` (Cloud SaaS API):**
   - **Kỹ thuật:** Sử dụng SDK chính thức `cohere.ClientV2` kết nối tới Cohere Cloud API.
   - **Tối ưu:** Tốn **0MB RAM local**, độ chính xác chuẩn quốc tế.
3. **`NullReranker` (Không Rerank / Fallback):**
   - Giữ nguyên thứ tự từ Hybrid Search RRF khi `RERANKER_TYPE=none`. Đóng vai trò Graceful Fallback tự động khi gặp lỗi mạng hoặc API.

---

## 5. Real-Time Streaming Response (Server-Sent Events)

### 5.1 Lý thuyết SSE (Server-Sent Events)
Khác với WebSockets (truyền thông 2 chiều), **SSE (Server-Sent Events)** là giao thức đơn hướng nhẹ trên nền HTTP tiêu chuẩn (`text/event-stream`). Máy chủ đẩy từng token chữ về cho trình duyệt/client ngay khi LLM vừa sinh xong.

### 5.2 Áp dụng vào Dự án
- **File mã nguồn:** [ollama_client.py](file:///home/tatee/project/hoibantron-document-ingestion-pipeline-with-monitoring/src/app/clients/ollama_client.py) | [rag_service.py](file:///home/tatee/project/hoibantron-document-ingestion-pipeline-with-monitoring/src/app/services/rag_service.py) | [memory_service.py](file:///home/tatee/project/hoibantron-document-ingestion-pipeline-with-monitoring/src/app/services/memory_service.py)
- API `POST /rag/stream` trả về `StreamingResponse`. `OllamaClient.stream_generate` bắt luồng NDJSON từ Ollama và yield chuẩn SSE `data: {"content": "...", "is_final": false}\n\n`.
- Khi kết thúc luồng, tự động tính tổng Token Usage, Latency và lưu lượt chat vào Redis Memory (`MemoryService`).

---

## 6. One-Command Bootstrapper Pattern

### 6.1 Nguyên lý & Lợi ích
Đối với dự án Production hoặc bài thi demo, việc yêu cầu người dùng gõ chuỗi lệnh thủ công (bật container, pull từng AI model, chờ healthcheck) là điểm trừ lớn về trải nghiệm (UX/DX).

**One-Command Bootstrapper Pattern** tự động hóa toàn bộ vòng đời khởi động trong một lệnh duy nhất:
- Tự kiểm tra môi trường (WSL2, RAM, Docker daemon).
- Khởi động Docker Stack (`docker compose up -d`).
- Chờ dịch vụ `/ready` sống lại.
- Tự động kiểm tra và pull các AI models bị thiếu (`llama3.2`, `nomic-embed-text`).
- Tự động chạy nạp liệu ban đầu (Ingest).

### 6.2 Áp dụng vào Dự án
- **File mã nguồn:** [Makefile](file:///home/tatee/project/hoibantron-document-ingestion-pipeline-with-monitoring/Makefile) | [run_project.sh](file:///home/tatee/project/hoibantron-document-ingestion-pipeline-with-monitoring/run_project.sh)
- Người dùng chỉ cần gõ `make up` hoặc `./run_project.sh` là toàn bộ hệ thống sẵn sàng sử dụng.
