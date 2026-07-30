# HƯỚNG DẪN KIẾN TRÚC RAG HYBRID, MONITORING & TÍCH HỢP OPENWEBUI
**Dự án:** Hội Bàn Tròn — Document Ingestion Pipeline with Monitoring
**Phiên bản:** Sprint 3 Update

---

## 1. Tổng quan Kiến trúc "Giao diện Kép" (Dual-UI Architecture)

Hệ thống được thiết kế phân tách vai trò rõ ràng giữa **Quản trị / Kỹ sư dữ liệu** và **Người dùng cuối (End-User)**:

```
[ NẠP TRI THỨC - ENTERPRISE INGESTION ]         [ HỎI ĐÁP - END-USER CHAT ]
(Admin / Kỹ sư dữ liệu)                         (Nhân viên / Khách hàng)
       |                                                |
       v                                                v
 Thả file vào data/inbox (hoặc POST /upload)   Chat trên OpenWebUI (:3000)
       |                                                |
       v                                                v
 [ Kafka -> Celery Worker :8000 ]                [ Model: hoibantron-rag-hybrid ]
       |                                                |
       +----- Băm BM25 Sparse + Dense                   |
       |      (GPU Ollama nomic-embed-text)             |
       v                                                |
 [ Vector DB Qdrant (Kho tri thức chuẩn) ] <--(RAG Fusion)--+
```

1. **Giao diện Dashboard Quản trị (`http://localhost:8000/`):**
   - Đặt tiêu đề web: **`HoiBanTron AI — Ingestion Dashboard`**.
   - Chuyên theo dõi thời gian thực tiến trình nạp tài liệu (`25% -> 50% -> 100%`) qua giao thức **WebSocket** + **Redis Pub/Sub**.
   - Giám sát tự động chất lượng AI với bộ chấm điểm **RAG Triad (LLM-as-a-Judge)** chạy ngầm bằng Celery Beat.
2. **Giao diện Người dùng cuối - OpenWebUI (`http://localhost:3000/`):**
   - Kết nối trực tiếp với Backend Hội Bàn Tròn thông qua giao thức chuẩn **OpenAI API Compatible (`/v1/chat/completions`)**.
   - Cung cấp trải nghiệm Chat hỏi đáp mượt mà, hỗ trợ Server-Sent Events (SSE) Streaming.

---

## 2. Các điểm sáng Kỹ thuật (Technical Highlights)

### 2.1. RAG Fusion (Multi-Query Expansion)
- Khi câu hỏi của người dùng có độ dài từ 5 từ trở lên (`WORD_THRESHOLD = 5`), hệ thống kích hoạt LLM `llama3.2` để tự động bẻ nhỏ câu hỏi phức tạp thành **3 câu hỏi con (`sub_queries`)**.
- **Sub-query Quality Filter:** Bộ lọc Regex & Token gạt bỏ các câu hỏi rác hoặc lời giải thích dư thừa, tự động fallback về câu hỏi gốc nếu cần thiết.

### 2.2. Hybrid Retrieval (BM25 + Dense RRF Fusion)
- Tìm kiếm song song trên 2 nhánh:
  - **Sparse Branch:** Băm từ khóa bằng thuật toán BM25 (BLAKE2b).
  - **Dense Branch:** Embed ngữ nghĩa AI bằng mô hình `nomic-embed-text` trên GPU NVIDIA RTX 5060 (CUDA).
- Hội tụ điểm số bằng thuật toán **Reciprocal Rank Fusion (RRF)** giúp loại bỏ hoàn toàn sai lệch khi tìm kiếm từ viết tắt hoặc mã số tài liệu.

### 2.3. Lá chắn Chống Ảo giác (Hallucination Guardrail)
- Nếu điểm độ tương đồng lớn nhất trong các chunk tìm thấy (`top_score`) **dưới ngưỡng 0.65 (`RAG_MIN_SCORE = 0.65`)**, hệ thống tự động từ chối trả lời:
  > *"Không tìm thấy thông tin đủ tin cậy trong tài liệu để trả lời câu hỏi của bạn."*

---

## 3. Hướng dẫn Tích hợp OpenWebUI (Cổng 3000)

### 3.1. Kết nối Model AI `hoibantron-rag-hybrid` vào OpenWebUI
Backend `fpt-api:8000` cung cấp 2 endpoints tương thích 100% với chuẩn OpenAI API:
- `GET /v1/models`: Trả về danh sách model.
- `POST /v1/chat/completions`: Xử lý hỏi đáp RAG Hybrid (Hỗ trợ Stream SSE).

#### Các bước cài đặt trên OpenWebUI:
1. Mở trình duyệt vào **`http://localhost:3000`**.
2. Nhấp vào nút **Settings (Cài đặt)** ở góc dưới bên trái -> Chọn **Admin Settings** -> Chọn **Connections**.
3. Tại phần **OpenAI API**, nhấp nút **`+` (Add Connection)**:
   - **API Base URL:** `http://fpt-api:8000/v1` (hoặc `http://host.docker.internal:8000/v1` / IP LAN).
   - **API Key:** `hoibantron`
4. Bấm nút **Verify Connection** (tải lại model) -> Báo màu xanh lá cây thành công.
5. Tại màn hình Chat chính, chọn Model **`hoibantron-rag-hybrid`** và bắt đầu trải nghiệm.

---

### 3.2. Cấu hình Nút "Upload Tri Thức Hội Bàn Tròn" trên OpenWebUI
Để người dùng có thể tải thẳng tài liệu vào kho tri thức `data/inbox` ngay trong khung chat của OpenWebUI:

1. Vào OpenWebUI -> Chọn **Workspace** -> Chọn **Tools** -> Bấm **`+` (Create Tool)**.
2. Đặt tên Tool: **`Upload Tri Thức Hội Bàn Tròn`**.
3. Dán đoạn code Python sau:
```python
import requests


class Tools:

    def __init__(self):
        pass

    def upload_to_hoibantron(self, file_path: str, filename: str) -> str:
        """
        Upload một file tài liệu trực tiếp vào kho tri thức Hội Bàn Tròn (data/inbox)
        để băm BM25 và nạp vào Qdrant.

        :param file_path: Đường dẫn file cục bộ cần upload.
        :param filename: Tên file (ví dụ: hopdong.pdf).
        """
        with open(file_path, "rb") as f:
            res = requests.post(
                f"http://fpt-api:8000/ingest/upload?filename={filename}",
                data=f.read(),
            )
        return res.json().get("message", "Upload thành công vào Hội Bàn Tròn!")
```
4. Bấm **Save**.
5. Khi chat, bật Tool này lên -> Tài liệu gửi qua Tool sẽ đi vào thẳng `data/inbox` và được `fpt-watcher` kích hoạt luồng Celery nạp vào Qdrant tự động.

---

## 4. API Endpoints mới

| Endpoint | Method | Mô tả |
| :--- | :--- | :--- |
| **`/ingest/upload`** | `POST` | Upload trực tiếp file tài liệu vào `data/inbox` (Hỗ trợ nhị phân/form-data). |
| **`/v1/models`** | `GET` | Danh sách model tương thích chuẩn OpenAI (`id: hoibantron-rag-hybrid`). |
| **`/v1/chat/completions`** | `POST` | Nhận tin nhắn chuẩn OpenAI, chạy qua luồng RAG Hybrid & RAG Fusion. |
