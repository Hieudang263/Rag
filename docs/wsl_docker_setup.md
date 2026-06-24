# Hướng dẫn Setup và Chạy Test với WSL / Docker (Tránh xung đột với Windows)

Tài liệu này hướng dẫn cách cấu hình môi trường phát triển và chạy test trên **WSL (Windows Subsystem for Linux)** hoặc **Docker** một cách mượt mà, không bị xung đột về cổng (ports), môi trường ảo (virtual environment), hoặc định dạng file với Windows Host.

---

## 1. Các Nguồn Xung Đột Thường Gặp & Giải Pháp

Khi chạy song song cả Windows và WSL/Docker, bạn rất dễ gặp các xung đột sau:

### A. Xung đột cổng dịch vụ (Port Conflicts)
*   **Ollama (Cổng 11434):** Nếu bạn cài Ollama trên Windows (chạy dưới dạng app Tray), nó sẽ chiếm dụng cổng `11434`. Khi bạn chạy Docker Compose có chứa dịch vụ Ollama, Docker sẽ báo lỗi `port is already allocated`.
*   **Qdrant (Cổng 6333 / 6334):** Có thể bị trùng nếu bạn chạy instance Qdrant trực tiếp trên Windows hoặc một container Docker khác đang chạy ngầm.
*   **FastAPI / API Server (Cổng 8000):** Trùng nếu bạn chạy `uvicorn` trên Windows và đồng thời chạy Container API.

> [!TIP]
> **Giải pháp tối ưu cho Ollama:**
> Nên sử dụng **Ollama cài trên Windows** để tận dụng tối đa GPU của máy vật lý (chạy cực nhanh), thay vì chạy Ollama trong Docker (chậm do chạy CPU, hoặc cấu hình GPU phức tạp).
> 1. Trên Windows, thiết lập biến môi trường hệ thống: `OLLAMA_HOST=0.0.0.0` để cho phép kết nối từ WSL/Docker.
> 2. Khởi động lại ứng dụng Ollama trên Windows (Quit ở System Tray rồi mở lại).
> 3. Trong cấu hình WSL hoặc Docker Compose, trỏ `OLLAMA_URL` về host Windows:
>    *   **Từ Docker Container:** `http://host.docker.internal:11434`
>    *   **Từ WSL (không Docker):** `http://localhost:11434` (WSL 2 tự động bridge localhost của Windows)
> 4. Comment hoặc xóa service `ollama` trong `docker-compose.yml` để không chạy container Ollama thừa.

---

### B. Xung đột Môi trường ảo Python (`.venv`)
Thư mục `.venv` tạo trên Windows chứa mã thực thi cho Windows (`Scripts/python.exe`). 
*   **KHÔNG** activate `.venv` của Windows từ WSL.
*   **KHÔNG** chạy test trên WSL bằng cách dùng `.venv` của Windows.

> [!IMPORTANT]
> **Giải pháp:** Tạo thư mục môi trường ảo riêng cho WSL (ví dụ: `.venv-wsl` hoặc để Poetry tự quản lý trong Cache của Linux).
> ```bash
> # Trên WSL (Ubuntu)
> cd /mnt/d/FSA/hoibantron-document-ingestion-pipeline-with-monitoring
> python3 -m venv .venv-wsl
> source .venv-wsl/bin/activate
> pip install --upgrade pip
> pip install -r src/requirements.txt
> pip install pytest pytest-asyncio httpx  # Các package phục vụ kiểm thử
> ```

---

### C. Xung đột định dạng xuống dòng (CRLF vs LF)
Windows sử dụng `\r\n` (CRLF), trong khi Linux/WSL/Docker sử dụng `\n` (LF). Nếu các file script (`.sh`) hoặc file code python lưu dưới định dạng CRLF, chúng sẽ bị lỗi cú pháp khi chạy trên WSL hoặc trong Container Docker.

> [!TIP]
> **Giải pháp:**
> 1. Cấu hình Git tự động chuyển đổi đầu cuối:
>    ```bash
>    git config --global core.autocrlf true
>    ```
> 2. Sử dụng công cụ `dos2unix` trên WSL để chuẩn hóa file nếu bị lỗi:
>    ```bash
>    sudo apt update && sudo apt install -y dos2unix
>    dos2unix scripts/*.sh
>    ```

---

## 2. Quy trình Setup & Chạy Test thực tế

### Lựa chọn 1: Chạy Test trên WSL (Khuyên Dùng khi Develop)
Cách này giúp bạn chạy test rất nhanh, dễ dàng debug từng file test thông qua VS Code cài extension `WSL`.

#### Bước 1: Khởi động Qdrant trên Docker (Chỉ chạy DB)
Chúng ta chỉ cần khởi động cơ sở dữ liệu vector Qdrant trên Docker, còn Ollama dùng của Windows.
Sửa file `docker-compose.yml` hoặc chạy riêng lẻ container Qdrant:
```bash
# Khởi động chỉ Qdrant ở chế độ background
docker compose up -d qdrant
```

#### Bước 2: Thiết lập file `.env` trên WSL
Tạo file `.env` tại root thư mục dự án trên WSL:
```env
QDRANT_URL=http://localhost:6333
OLLAMA_URL=http://localhost:11434  # Trỏ về Ollama của Windows Host
COLLECTION_NAME=documents_test     # Dùng collection riêng cho test
API_HOST=0.0.0.0
API_PORT=8000
```

#### Bước 3: Chạy Test bằng Pytest
Kích hoạt môi trường ảo WSL và chạy pytest:
```bash
source .venv-wsl/bin/activate
# Thêm src vào PYTHONPATH để pytest nhận diện các module của dự án
PYTHONPATH=src pytest tests/ -v
```

---

### Lựa chọn 2: Chạy Test hoàn toàn trong Docker (Isolated Environment)
Cách này đảm bảo môi trường chạy test cô lập hoàn toàn 100% giống như trên Production/CI-CD, không phụ thuộc vào WSL cục bộ.

#### Bước 1: Tạo file cấu hình Test `docker-compose.test.yml`
Tạo một file Docker Compose riêng để phục vụ chạy test để không làm ảnh hưởng đến các DB đang chạy của môi trường dev.

```yaml
version: '3.8'

services:
  qdrant-test:
    image: qdrant/qdrant:v1.13.4
    container_name: fpt-qdrant-test
    ports:
      - "6335:6333" # Sử dụng cổng 6335 để tránh xung đột cổng 6333 dev
    healthcheck:
      test: ["CMD-SHELL", "bash -c 'cat < /dev/null > /dev/tcp/127.0.0.1/6333'"]
      interval: 5s
      timeout: 2s
      retries: 5

  test-runner:
    build:
      context: ./src
      dockerfile: Dockerfile
    container_name: fpt-test-runner
    depends_on:
      qdrant-test:
        condition: service_healthy
    environment:
      - QDRANT_URL=http://qdrant-test:6333
      - OLLAMA_URL=http://host.docker.internal:11434 # Kết nối với Ollama chạy trên Windows
      - COLLECTION_NAME=documents_test
    volumes:
      - ./src:/app/src
      - ./tests:/app/tests
    # Đè lệnh mặc định CMD của Dockerfile bằng lệnh chạy pytest
    command: python -m pytest tests/ -v
    extra_hosts:
      - "host.docker.internal:host-gateway" # Cho phép container kết nối với localhost của Windows
```

#### Bước 2: Chạy suite test bằng một lệnh duy nhất
Từ WSL terminal hoặc Command Prompt/PowerShell trên Windows, bạn đều có thể chạy lệnh này:
```bash
docker compose -f docker-compose.test.yml up --build --abort-on-container-exit
```

> [!NOTE]
> *   `--build`: Đảm bảo rebuild container nếu có thay đổi trong `src/Dockerfile` hoặc code.
> *   `--abort-on-container-exit`: Tự động dừng và dọn dẹp tất cả các container liên quan (bao gồm cả `qdrant-test`) ngay sau khi container `test-runner` hoàn thành việc chạy test.

---

## 3. Checklist Khắc phục Sự cố nhanh

| Lỗi gặp phải | Nguyên nhân | Cách xử lý |
| :--- | :--- | :--- |
| `port is already allocated` | Cổng 11434 hoặc 8000 đã bị chiếm dụng trên Windows. | Tắt ứng dụng Ollama trên Windows System Tray hoặc dùng Task Manager để kill tiến trình đang chiếm cổng. |
| `Connection refused` (từ Container Docker trỏ tới Ollama) | `OLLAMA_HOST` trên Windows chưa được set hoặc Container chưa nhận diện được `host.docker.internal`. | 1. Thiết lập `OLLAMA_HOST=0.0.0.0` trên Windows.<br>2. Thêm `extra_hosts` vào dịch vụ trong docker-compose như hướng dẫn. |
| `ModuleNotFoundError: No module named 'app'` | Thiếu PYTHONPATH khi chạy pytest thủ công. | Chạy lệnh dưới dạng `PYTHONPATH=src pytest tests/` hoặc thêm `sys.path.insert` trong file test. |
| `standard_init_linux.go: exec format error` | File script hoặc file chạy có định dạng xuống dòng CRLF của Windows. | Chạy `dos2unix <filename>` trên WSL. |
