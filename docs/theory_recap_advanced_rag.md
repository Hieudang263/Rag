# Lý Thuyết & Hướng Dẫn Tối Ưu RAG Nâng Cao (Advanced RAG Theory Recap)

Tài liệu này tổng hợp lý thuyết nền tảng và cách áp dụng thực tế trong dự án cho các kỹ thuật RAG nâng cao: **Hybrid Search (Dense + BM25)**, **Reciprocal Rank Fusion (RRF)**, **Pluggable Cross-Encoder Reranking (ONNX & Cloud API)**, **Streaming Response (SSE)** và **One-Command Bootstrapper Automation**.

---

## 0. So Sánh Tổng Quan: Basic RAG vs. Advanced RAG

Sơ đồ dưới đây minh họa sự khác biệt kiến trúc giữa mô hình RAG cơ bản (Basic RAG) và mô hình RAG Nâng cao (Advanced RAG) đang được triển khai trong dự án này:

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

        subgraph Phase1["Phase 1: Retrieval (Tìm kiếm & Truy xuất)"]
            direction LR
            AQ("Câu hỏi") --> AMem["Conversational Memory"]
            AMem --> AHyb{"Hybrid Search\n(Dense + BM25)"}
            AHyb --> ARRF["RRF Fusion\n(Trộn hạng)"]
        end

        subgraph Phase2["Phase 2: Rerank & Generation (Tinh lọc & Sinh)"]
            direction LR
            ARerank["Cross-Encoder\nReranker"] --> ATopK["Top-K Chunks\n(Chính xác)"]
            ATopK --> AGuard{"Confidence\nGuardrail"}
            AGuard -- "Pass" --> ALLM["LLM Generation\n(Streaming SSE)"]
            AGuard -. "Fail" .-> AFail["Báo 'Không tìm thấy'"]
            ALLM --> AAns("Câu trả lời\n(Citations)")
        end

        %% Nối 2 phase lại với nhau (tạo đường gấp khúc)
        ARRF ==> ARerank
    end
```

---

## 1. Lý Thuyết Hybrid Search: Dense Vector vs. Sparse Vector (BM25)

### 1.1 Nguyên lý
Trong hệ thống Retrieval-Augmented Generation (RAG) chuẩn Production, việc chỉ sử dụng một phương pháp tìm kiếm duy nhất thường bộc lộ những nhược điểm cố hữu:

- **Dense Vector Search (Ngữ nghĩa):**
  - **Cơ chế:** Biến đổi câu văn thành Vector đa chiều (ví dụ `768` chiều với `nomic-embed-text`) và tìm kiếm theo khoảng cách góc Cosine Similarity.
  - **Ưu điểm:** Hiểu được ngữ nghĩa, từ đồng nghĩa, ý định người dùng (ví dụ: *"xe hơi"* tự động khớp với *"ô tô"*).
  - **Nhược điểm:** Dễ bỏ sót các từ khóa chính xác tuyệt đối như mã sản phẩm, số hiệu hợp đồng, tên riêng, thuật ngữ viết tắt (`ERR-502`, `HD-2024-X9`, `Nguyễn Văn A`).

- **Sparse Vector / BM25 Search (Từ khóa chính xác):**
  - **Cơ chế:** Dựa trên thuật toán BM25 (Best Matching 25) tính toán tần suất xuất hiện từ (Term Frequency - TF) và tần suất nghịch đảo tài liệu (Inverse Document Frequency - IDF) để đại diện cho văn bản dưới dạng Vector thưa (Sparse Vector).
  - **Ưu điểm:** Bắt chính xác 100% các từ khóa độc nhất, mã định danh, số hiệu.
  - **Nhược điểm:** Không hiểu ngữ nghĩa, hoàn toàn thất bại khi người dùng dùng từ đồng nghĩa hoặc câu hỏi diễn đạt khác từ trong tài liệu.

- **Hybrid Search (Kết hợp Lai):**
  - Kết hợp sức mạnh của cả 2 phương pháp: Vừa không bỏ sót từ khóa chính xác (BM25), vừa bắt trọn ngữ nghĩa thông minh (Dense Vector).

### 1.2 Áp dụng vào Dự án
- **File mã nguồn:** [sparse_encoder.py] [qdrant_client.py] [retriever.py]
- Sử dụng `FastEmbed` (`Qdrant/bm25`) để tạo Sparse Vector cho từng chunk và lưu song song 2 vector trong Qdrant collection:
  - Vector Dense: `nomic-embed-text` (`768` dimensions).
  - Vector Sparse: `text-sparse` (BM25 indices & values).

---

## 2. Thuật Toán Reciprocal Rank Fusion (RRF)

### 2.1 Nguyên lý
Khi thực hiện Hybrid Search, hai phương pháp Dense và Sparse trả về các điểm số (Scores) thuộc hai thang đo hoàn toàn khác nhau (Cosine Score từ `0..1` vs. BM25 Score từ `0..100+`). Không thể cộng trực tiếp 2 điểm số này với nhau.

**Reciprocal Rank Fusion (RRF)** giải quyết vấn đề này bằng cách chỉ dựa vào **Thứ hạng (Rank)** của tài liệu trong từng danh sách kết quả thay vì dựa vào điểm số gốc:

$$RRF\_Score(d) = \sum_{m \in M} \frac{1}{k + r_m(d)}$$

Trong đó:
- $M$: Tập hợp các phương pháp tìm kiếm (Dense, Sparse).
- $r_m(d)$: Thứ hạng (0-based hoặc 1-based) của tài liệu $d$ trong danh sách kết quả của phương pháp $m$.
- $k$: Hằng số làm dịu (Smoothing Constant), thường chọn $k = 60$. Hằng số này giúp giảm khoảng cách quá lớn giữa thứ hạng đầu và thứ hạng sau.

### 2.2 Áp dụng vào Dự án & Bảo vệ Guardrail
- **File mã nguồn:** [rank_fusion.py] [rag_service.py]
- **Điểm sáng bảo vệ Guardrail:** Điểm RRF phản ánh thứ hạng tổng hợp nhưng làm mất đi giá trị Cosine Similarity tuyệt đối. Do đó, hệ thống giữ lại điểm Cosine từ nhánh Dense Search và dùng `max(cosine_score)` để kiểm tra với `RAG_MIN_SCORE` trước khi cho phép LLM sinh câu trả lời, đảm bảo tính năng chống **Hallucination** hoạt động chính xác 100%.

---

## 3. Kiến Trúc Pluggable Reranker (ONNX Quantization & Cohere Cloud API)

### 3.1 Lý thuyết Cross-Encoder Reranking
Sau khi Hybrid Search trả về danh sách Top 20 chunks (Recall cao), việc đưa cả 20 chunks vào LLM dễ gây ra hiện tượng nhiễu ngữ cảnh (*Lost in the Middle*). Mô hình **Cross-Encoder Reranker** sẽ đọc đồng thời cặp `(Câu hỏi, Chunk)` để chấm lại điểm tương quan chính xác tuyệt đối, chọn ra Top 3-5 chunks tốt nhất.

### 3.2 Thiết kế Pluggable Architecture (Strategy Pattern)
Hệ thống thiết kế theo mẫu **Strategy Pattern** linh hoạt, cho phép chuyển đổi chế độ Reranker qua file cấu hình `.env` (`RERANKER_TYPE`):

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
   - **Tối ưu:** Giảm dung lượng thư viện từ 2GB (PyTorch) xuống 50MB, RAM tiêu tốn `< 200MB`, độ trễ `< 300ms` trên CPU. Hoàn toàn an toàn cho môi trường WSL2/Docker không lo tràn RAM.
2. **`CohereReranker` (Cloud SaaS API):**
   - **Kỹ thuật:** Sử dụng SDK chính thức `cohere.ClientV2` kết nối tới Cohere Cloud API.
   - **Tối ưu:** Tốn **0MB RAM local**, độ chính xác chuẩn quốc tế.
3. **`NullReranker` (Không Rerank / Fallback):**
   - Giữ nguyên thứ tự từ Hybrid Search RRF khi `RERANKER_TYPE=none`. Đóng vai trò Graceful Fallback tự động khi gặp lỗi mạng/API.

---

## 4. Real-time Streaming Response (Server-Sent Events)

### 4.1 Lý thuyết SSE (Server-Sent Events)
Khác với WebSockets (truyền thông 2 chiều), **SSE (Server-Sent Events)** là giao thức đơn hướng nhẹ trên nền HTTP tiêu chuẩn (`text/event-stream`). Máy chủ đẩy từng token chữ về cho trình duyệt/client ngay khi LLM vừa sinh xong.

### 4.2 Áp dụng vào Dự án
- **File mã nguồn:** [ollama_client.py] [rag_service.py] [chat.py]
- API `POST /rag/stream` trả về `StreamingResponse`. `OllamaClient.stream_generate` bắt luồng NDJSON từ Ollama và yield chuẩn SSE `data: {"content": "...", "is_final": false}\n\n`.
- Khi kết thúc luồng, tự động tính tổng Token Usage, Latency và lưu lượt chat vào Redis Memory (`MemoryService`).

---

## 5. One-Command Bootstrapper Pattern

### 5.1 Nguyên lý & Lợi ích
Đối với dự án Production hoặc bài thi demo, việc yêu cầu người dùng gõ chuỗi lệnh thủ công (bật container, pull từng AI model, chờ healthcheck) là điểm trừ lớn về trải nghiệm (UX/DX).

**One-Command Bootstrapper Pattern** tự động hóa toàn bộ vòng đời khởi động trong một lệnh duy nhất:
- Tự kiểm tra môi trường (WSL2, RAM, Docker daemon).
- Khởi động Docker Stack (`docker compose up -d`).
- Chờ dịch vụ `/ready` sống lại.
- Tự động kiểm tra và pull các AI models bị thiếu (`llama3.2`, `nomic-embed-text`).
- Tự động chạy nạp liệu ban đầu (Ingest).

### 5.2 Áp dụng vào Dự án
- **File mã nguồn:** [Makefile] [run_project.sh]
- Người dùng chỉ cần gõ `make up` hoặc `./run_project.sh` là toàn bộ hệ thống sẵn sàng sử dụng.
