# Sprint 1 Backlog (Source 2)

| Task ID | Module/Category | Task (Sprint Backlog Item) | Priority | Est (MD) | PIC 1 | PIC 2 | Plan Start Date | Plan End Date | Actual Start Date | Actual End Date | Output/ Deliverable |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1.1.1 | Foundations | Tạo Git repo, setup rule branch (main/dev), viết README.md hướng dẫn clone. | Cao | 0.50 | Châu | | 15/06/2026 | 15/06/2026 | | | Kho mã nguồn trên GitHub/GitLab, có README cơ bản. |
| 1.2.1 | Foundations | Viết script bootstrap.sh tạo thư mục data/inbox, cấp quyền thư mục. | Cao | 0.50 | Thái | Huy | 16/06/2026 | 17/06/2026 | | | Script chạy bash tạo sẵn môi trường thư mục local. |
| 1.3.1 | Compose Stack | Viết docker-compose.yml cho service Qdrant (map port 6333, volume). | Cao | 0.50 | Huy | Thái | 19/06/2026 | 19/06/2026 | | | Qdrant container up và truy cập được qua localhost. |
| 1.3.2 | Compose Stack | Thêm service Ollama vào Compose, cấu hình tự động pull model. | Cao | 0.50 | Thái | Tấn | 18/06/2026 | 19/06/2026 | | | Ollama up cùng DB, tải sẵn model (ví dụ llama3/phi3). |
| 1.3.3 | Compose Stack | Viết Dockerfile cho FastAPI, đưa service API vào file Compose | Cao | 1.00 | Thái | Hiếu | 19/06/2026 | 20/06/2026 | | | Cụm 3 container liên kết mạng thành công. |
| 1.4.1 | API Setup | Cấu hình main.py, thiết lập FastAPI app, CORS, OpenAPI tags. | Cao | 1.00 | Huy | Thái | 18/06/2026 | 18/06/2026 | | | Swagger UI truy cập được trên trình duyệt. |
| 1.4.2 | API Setup | Lập trình route GET /health kiểm tra liveness đơn giản. | Cao | 1.00 | Châu | | 19/06/2026 | 19/06/2026 | | | Trả về JSON {"status": "ok"} qua curl |
| 1.4.3 | API Setup | GET/health/detailed: diag Qdrant Ollama (async gather) | | 1.00 | Hy | | | | | | |
| 1.5.1 | Ingestion MVP | Viết hàm quét đệ quy folder /data/inbox lấy danh sách file | Cao | 1.00 | Hy | Châu | 21/06/2026 | 21/06/2026 | | | Hàm trả về mảng các đường dẫn file hợp lệ. |
| 1.5.2 | Ingestion MVP | Viết hàm parser đọc nội dung file txt thành chuỗi string. | Cao | 2.00 | Châu | Tấn | 21/06/2026 | 22/06/2026 | | | Đọc thành công text thô, xử lý lỗi encoding (UTF-8). |
| 1.5.3 | Ingestion MVP | Viết hàm parser đọc nội dung file md (loại bỏ markdown dư thừa). | Cao | 1.00 | Huy | Châu | 22/06/2026 | 23/06/2026 | | | Text sạch, không dính ký tự code block hay header lỗi |
| 1.6.1 | Ingestion MVP | Tích hợp LangChain RecursiveCharacterTextSplitter. | Cao | 1.00 | Tấn | Hiếu | 24/06/2026 | 25/06/2026 | | | Code gọi được hàm chia văn bản của LangChain. |
| 1.6.2 | Ingestion MVP | Cấu hình load CHUNK_SIZE, CHUNK_OVERLAP từ biến môi trường. | Cao | 1.00 | Tấn | Tấn | 24/06/2026 | 25/06/2026 | | | Chunking thay đổi linh hoạt theo cấu hình env. |
| 1.6.3 | Ingestion MVP | Viết Unit test nhỏ kiểm tra hàm chunking cắt đúng số ký tự | Trung | 1.00 | Tấn | Tấn | 25/06/2026 | 26/06/2026 | | | Pass test case, không cắt cụt từ ngữ rưỡi chừng. |
| 1.6.4 | Ingestion MVP | Multi-strategy: fixed/recursive/semantic switching | | 2.00 | Tấn | Huy | | | | | |
| 1.7.1 | Embeddings & DB | Viết class client kết nối API Ollama để sinh embeddings | Cao | 1.50 | Châu | | 25/06/2026 | 26/06/2026 | | | Gửi chuỗi text -> nhận lại mảng float (vector). |
| 1.7.2 | Embeddings & DB | Khởi tạo Qdrant client, logic tạo Collection tự động nếu chưa có | Cao | 1.00 | Châu | | 24/06/2026 | 25/06/2026 | | | Collection sẵn sàng nhận data với dimension đúng chuẩn. |
| 1.7.3 | Embeddings & DB | Viết hàm Upsert: Nhận mảng text giả (mock), sinh vector và đẩy vào Qdrant | Cao | 1.50 | Châu | | 26/06/2026 | 27/06/2026 | | | Vector và payload giả có mặt trong Qdrant. |
| 1.7.4 | Embeddings & DB | Benchmark latency: so sánh 2-3 model embedding | Cao | 1.00 | | | | | | | |
| 1.8.1 | Ingestion MVP | Lập trình endpoint POST /ingest/run để nhận request trigger. | Cao | 1.00 | Huy | Hy | 26/06/2026 | 27/06/2026 | | | Khung API chuẩn bị sẵn sàng nhận logic. |
| 1.8.2 | Ingestion MVP | Ghép nối: Đọc file -> Chunking -> Cập nhật log console. | Cao | 1.00 | Huy | Hiếu | 27/06/2026 | 28/06/2026 | | | Pipeline chạy mượt nửa đầu. |
| 1.8.3 | Ingestion MVP | Ghép nối: Text chunks -> Gọi Embeddings -> Upsert Qdrant. | Cao | 1.00 | Hy | | 27/06/2026 | 28/06/2026 | | | Pipeline chạy mượt toàn bộ, hoàn thành MVP. |
| 1.9.1 | Testing | Chuẩn bị 5-10 file text mẫu (dataset mini) bỏ vào inbox để test. | Trung | 0.50 | Tấn | Huy | 27/06/2026 | 27/06/2026 | | | Bộ data mẫu chuẩn bị sẵn. |
| 1.9.2 | Testing | Viết script test_health.sh dùng curl. Chạy tay POST /ingest/run. | Trung | 0.50 | Huy | | 28/06/2026 | 28/06/2026 | | | Script trả mã 200, DB có data khớp với file mẫu. |
| 1.10.1 | Theory Recap | Viết tổng hợp lý thuyết Git, Docker, Compose, WSL2. | Cao | 1.50 | Thái | Hy, Hiếu | 28/06/2026 | | | | Nửa đầu tài liệu Recap hoàn chỉnh. |
| 1.10.2 | Theory Recap | Viết tổng hợp lý thuyết FastAPI, Embeddings, Vector DB. | Cao | 1.50 | Châu | | 27/06/2026 | 28/06/2026 | | | Nửa sau tài liệu Recap hoàn chỉnh. |

**Tổng Est:** 27.00 MD
**Hiếu:** 5 | **Tấn:** 5.5 | **Châu:** 5.5 | **Hy:** 4 | **Thái:** 3.5 | **Huy:** 3.5
