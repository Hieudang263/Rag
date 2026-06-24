# Tài liệu Lý thuyết & Hướng dẫn Chạy Chunking Test

Tài liệu này trình bày lý thuyết về **Chunking** (chia nhỏ văn bản) trong hệ thống RAG (Retrieval-Augmented Generation), kiến trúc module `chunking_service.py` và hướng dẫn chi tiết cách thiết lập, vận hành, kiểm thử (tests) module này.

---

## 1. Lý Thuyết Về Chunking Trong RAG

### 1.1. Chunking là gì? Tại sao cần Chunking?
Trong các hệ thống RAG, **Chunking** là quá trình chia một tài liệu văn bản lớn (PDF, Word, Markdown,...) thành các đoạn nhỏ hơn gọi là **Chunks** trước khi đưa qua mô hình Embedding để lưu vào Vector Database (ở dự án này là Qdrant).

Lý do cần chia nhỏ văn bản:
1.  **Hạn chế của mô hình Embedding (Context Window):** Các mô hình Embedding có giới hạn số lượng token đầu vào (ví dụ: 512 hoặc 8192 tokens). Việc gửi một tài liệu quá dài sẽ khiến nội dung bị cắt bỏ (truncated).
2.  **Độ chính xác của Vector đại diện:** Một đoạn văn ngắn thường biểu diễn một ý niệm tập trung. Tài liệu quá dài sẽ chứa nhiều chủ đề khác nhau, làm loãng vector embedding và làm giảm độ chính xác khi tìm kiếm tương đồng (Semantic Search).
3.  **Hạn chế context window của LLM:** Khi truy vấn, chúng ta chỉ gửi các chunk liên quan nhất đến câu hỏi của người dùng vào prompt của LLM. Chunk quá lớn sẽ chiếm hết dung lượng context window của LLM và tăng chi phí token vô ích.

---

### 1.2. Chiến Lược "Recursive Character Splitting"
Dự án sử dụng chiến lược **Tách ký tự đệ quy (Recursive Character Splitting)** thông qua class `Chunker`. Thay vì cắt cứng tài liệu theo số lượng ký tự (có thể làm đứt đôi một câu hoặc một từ), thuật toán này sử dụng một danh sách các ký tự phân tách (**separators**) theo thứ tự ưu tiên giảm dần:

```python
_SEPARATORS = ["\n\n", "\n", ". ", " ", ""]
```

#### Quy trình hoạt động của thuật toán đệ quy:
1.  **Tách theo đoạn văn (`\n\n`):** Cố gắng chia tài liệu tại các ranh giới đoạn văn trước tiên.
2.  **Tách theo dòng (`\n`):** Nếu một đoạn văn vẫn dài hơn `chunk_size`, nó sẽ được tách tại các dòng mới.
3.  **Tách theo câu (`. `):** Nếu một dòng vẫn quá dài, nó sẽ được tách tại dấu chấm kết thúc câu.
4.  **Tách theo từ (` `):** Tách tại khoảng trắng (khoảng cách giữa các từ).
5.  **Tách cứng ký tự (`""`):** Biện pháp cuối cùng nếu từ hoặc chuỗi ký tự liền nhau quá dài.

#### Cơ chế Gộp (Merge) & Sliding Window:
Sau khi tách văn bản thành các đoạn cực nhỏ, `Chunker` tiến hành gộp chúng lại với nhau sao cho tổng độ dài của mỗi chunk đạt gần sát mức `chunk_size` nhất để tối ưu số lượng chunk:
*   **`chunk_size`**: Số ký tự tối đa cho mỗi chunk (mặc định: `500`).
*   **`chunk_overlap`**: Số ký tự trùng lặp ở cuối chunk trước và đầu chunk sau (mặc định: `50`). Overlap giúp giữ được ngữ cảnh liên kết giữa các ranh giới của các chunk kề nhau, tránh mất mát thông tin chuyển tiếp.

---

## 2. Kiến Trúc Mã Nguồn (Code Architecture)

Module chunking nằm tại: [`src/app/services/chunking_service.py`](file:///d:/FSA/hoibantron-document-ingestion-pipeline-with-monitoring/src/app/services/chunking_service.py)

*   **`Chunk` (Dataclass):** Đại diện cho một chunk kết quả, bao gồm:
    *   `index`: Thứ tự của chunk (bắt đầu từ 0).
    *   `text`: Nội dung văn bản của chunk.
    *   `char_start` & `char_end`: Vị trí ký tự bắt đầu và kết thúc của chunk này trong văn bản gốc.
*   **`ChunkingResult` (Dataclass):** Kết quả tổng hợp chứa danh sách các `Chunk` cùng siêu dữ liệu (metadata) của file nguồn (`source`), cấu hình `chunk_size`, `chunk_overlap`.
*   **`Chunker` (Class):** Chứa logic đệ quy tách văn bản (`_recursive_split`) và gộp văn bản với overlap (`_merge_splits`).
*   **`make_chunker_from_settings()`**: Hàm tiện ích đọc cấu hình động từ `.env` (qua `Settings`) để khởi tạo `Chunker`.

---

## 3. Hướng Dẫn Thiết Lập Môi Trường & Chạy Test

Hệ thống test được viết bằng thư viện `pytest` và nằm tại: [`tests/test_chunking_service.py`](file:///d:/FSA/hoibantron-document-ingestion-pipeline-with-monitoring/tests/test_chunking_service.py)

### 3.1. Thiết lập Môi trường ảo (Virtual Environment)
Bạn cần kích hoạt môi trường ảo chứa các dependencies cần thiết để chạy pytest.

#### Trên Windows (Command Prompt hoặc PowerShell):
```powershell
# Kích hoạt môi trường ảo nếu đã tạo
.venv\Scripts\activate

# Nếu chưa cài thư viện test
pip install pytest pytest-asyncio
```

#### Trên WSL (Linux / Ubuntu):
```bash
# Tạo môi trường ảo riêng cho Linux để tránh xung đột với Windows
python3 -m venv .venv-wsl
source .venv-wsl/bin/activate

# Cài đặt thư viện
pip install -r src/requirements.txt
pip install pytest pytest-asyncio
```

---

### 3.2. Hướng dẫn Chạy Test

#### Cách 1: Chạy tất cả các test trong file chunking
Để chạy toàn bộ các test case liên quan đến chunking:
```bash
# Lưu ý: cần thiết lập PYTHONPATH để Python tìm thấy thư mục src
# Trên Windows (PowerShell):
$env:PYTHONPATH="src"
python -m pytest tests/test_chunking_service.py -v

# Trên WSL / Linux:
PYTHONPATH=src pytest tests/test_chunking_service.py -v
```

#### Cách 2: Chạy một nhóm hoặc một test case cụ thể
Nếu bạn đang viết code hoặc debug một test cụ thể, dùng cờ `-k` để chọn tên test:
```bash
# Ví dụ chỉ chạy lớp test khởi tạo TestChunkerInit
PYTHONPATH=src pytest tests/test_chunking_service.py -k "TestChunkerInit" -v

# Ví dụ chỉ chạy một hàm test cụ thể
PYTHONPATH=src pytest tests/test_chunking_service.py -k "test_invalid_chunk_size_zero" -v
```

#### Cách 3: Chạy test thông qua Docker
Nếu bạn muốn chạy test trong một container cô lập hoàn toàn:
```bash
# Tạo/chạy thông qua lệnh compose
docker compose run --entrypoint "python -m pytest tests/test_chunking_service.py -v" api
```

---

## 4. Các Ca Kiểm Thử (Test Cases) Đã Được Triển Khai
File `tests/test_chunking_service.py` bao gồm 21 test cases kiểm tra đầy đủ các góc cạnh logic:

1.  **`TestChunkerInit`**: Kiểm tra việc khởi tạo hợp lệ/không hợp lệ (size <= 0, overlap < 0, overlap >= size).
2.  **`TestShortText`**: Kiểm tra văn bản ngắn hơn `chunk_size` chỉ ra 1 chunk duy nhất, hoặc văn bản rỗng trả về danh sách rỗng.
3.  **`TestChunkingLogic`**: Kiểm tra việc tách nhiều đoạn văn, kiểm tra không có chunk nào rỗng sau khi trim, đảm bảo không có chunk nào vượt quá độ dài tối đa cấu hình, và các index tăng dần tuần tự.
4.  **`TestIdempotency`**: Kiểm tra tính nhất quán (cùng đầu vào phải luôn cho ra cùng một tập chunk đầu ra).
5.  **`TestEdgeCases`**: Kiểm tra các trường hợp đặc biệt như văn bản chỉ gồm khoảng trắng, `chunk_size = 1` (trường hợp biên cực hạn), và bảo toàn thông tin `source` nguồn.
