# Giải thích từng dòng code — dành cho người mới bắt đầu Python

Tài liệu này đi qua **từng file**, **từng dòng**, giải thích cú pháp Python và ý nghĩa cụ thể trong dự án.

---

## Mục lục

1. [core/config.py](#1-coreconfigpy)
2. [main.py](#2-mainpy)
3. [api/router.py](#3-apirouterpy)
4. [api/routes/health.py](#4-apirouteshealthpy)
5. [api/routes/ingest.py](#5-apiroutesingestpy)
6. [middleware/request_id.py](#6-middlewarerequest_idpy)
7. [controllers/health_controller.py](#7-controllershealth_controllerpy)
8. [controllers/ingest_controller.py](#8-controllersingest_controllerpy)
9. [services/reader_service.py](#9-servicesreader_servicepy)
10. [services/chunking_service.py](#10-serviceschunking_servicepy)
11. [services/embedding_service.py](#11-servicesembedding_servicepy)
12. [clients/qdrant_client.py](#12-clientsqdrant_clientpy)
13. [schemas/chunking.py](#13-schemaschunkingpy)

---

## 1. `core/config.py`

File này chứa toàn bộ **cấu hình** của ứng dụng — URL server, tên model, kích thước chunk...

```python
import os
```
> `import` nghĩa là "mang thư viện vào để dùng".  
> `os` là thư viện có sẵn trong Python, cho phép đọc **biến môi trường** (environment variable) — tức là các giá trị được cài đặt bên ngoài code, ví dụ trong file `.env` hoặc trong `docker-compose.yml`.

```python
from dataclasses import dataclass
```
> `from ... import ...` — lấy 1 thứ cụ thể từ 1 thư viện, thay vì lấy cả thư viện.  
> `dataclass` là một **decorator** (xem bên dưới) giúp tự động tạo các hàm cơ bản cho class như `__init__`, `__repr__`.

```python
@dataclass(frozen=True)
```
> Dấu `@` trước class là **decorator** — nó "bọc" class bên dưới và bổ sung tính năng.  
> `frozen=True` nghĩa là sau khi tạo xong object, **không ai được phép thay đổi** giá trị bên trong. Như một cuốn sách đã in xong — chỉ đọc, không sửa.

```python
class Settings:
```
> `class` định nghĩa một **kiểu dữ liệu mới** — như tạo ra một khuôn mẫu.  
> `Settings` là tên khuôn mẫu đó. Một `Settings` sẽ chứa tất cả các giá trị cài đặt.

```python
    qdrant_url: str = os.getenv("QDRANT_URL", "http://qdrant:6333")
```
> Đây là 1 **thuộc tính** (attribute) của class — giống như 1 ô trong bảng dữ liệu.  
> `qdrant_url: str` — tên là `qdrant_url`, kiểu dữ liệu là `str` (chuỗi văn bản).  
> `= os.getenv("QDRANT_URL", "http://qdrant:6333")` — giá trị mặc định:  
> &nbsp;&nbsp;- `os.getenv("QDRANT_URL", ...)` đọc biến môi trường tên `QDRANT_URL`  
> &nbsp;&nbsp;- Nếu biến đó không tồn tại → dùng giá trị dự phòng `"http://qdrant:6333"`  
> Khi chạy trong Docker, `qdrant` chính là tên container Qdrant trong `docker-compose.yml`.

```python
    ollama_url: str = os.getenv("OLLAMA_URL", "http://ollama:11434")
```
> Tương tự — URL để kết nối đến server Ollama (chạy LLM cục bộ).  
> Cổng `11434` là cổng mặc định của Ollama.

```python
    model_name: str = os.getenv("MODEL_NAME", "llama3.2")
```
> Tên model LLM dùng để tạo embedding. Mặc định là `llama3.2`.

```python
    collection_name: str = os.getenv("COLLECTION_NAME", "documents")
```
> Tên "bảng" trong Qdrant để lưu vector. Giống như tên bảng trong database thông thường.

```python
    chunk_size: int = int(os.getenv("CHUNK_SIZE", "500"))
```
> `int` — kiểu số nguyên.  
> `os.getenv(...)` luôn trả về **chuỗi văn bản** (hoặc `None`), nên phải dùng `int(...)` để chuyển sang số.  
> `"500"` → `500`.  
> `chunk_size` là số ký tự tối đa mỗi đoạn văn bản sau khi chia nhỏ.

```python
    chunk_overlap: int = int(os.getenv("CHUNK_OVERLAP", "50"))
```
> Số ký tự trùng lặp giữa 2 chunk liền kề — để không mất ngữ cảnh ở ranh giới.

```python
    chunk_strategy: str = os.getenv("CHUNK_STRATEGY", "recursive")
```
> Chiến lược chia văn bản: `"recursive"`, `"fixed"`, hoặc `"semantic"`.

```python
    vector_size: int = int(os.getenv("VECTOR_SIZE", "3072"))
```
> Số chiều của vector embedding. Model `llama3.2` tạo ra vector 3072 chiều.

```python
    top_k: int = int(os.getenv("TOP_K", "5"))
```
> Khi tìm kiếm, trả về tối đa 5 kết quả gần nhất. (Hiện tại chưa dùng trong code, chuẩn bị cho RAG query.)

```python
    ingest_folder: str = os.getenv("INGEST_FOLDER", "/app/data/inbox")
```
> Đường dẫn thư mục chứa file cần xử lý bên trong container Docker.

```python
    api_host: str = os.getenv("API_HOST", "0.0.0.0")
```
> `0.0.0.0` nghĩa là lắng nghe từ **tất cả địa chỉ mạng** — không giới hạn chỉ localhost.

```python
    api_port: int = int(os.getenv("API_PORT", "8000"))
```
> Cổng API server lắng nghe. Mặc định `8000`.

```python
settings = Settings()
```
> Tạo **một object duy nhất** từ class `Settings`.  
> Dòng này chạy ngay khi file được `import` lần đầu.  
> Mọi file khác `from app.core.config import settings` đều nhận **cùng một object** này (singleton).

---

## 2. `main.py`

File này là **điểm khởi đầu** của toàn bộ ứng dụng — nơi FastAPI được tạo ra.

```python
from fastapi import FastAPI
```
> Lấy class `FastAPI` từ thư viện `fastapi`.  
> `FastAPI` là lớp cốt lõi — nó quản lý toàn bộ routing, validation, serialization.

```python
from app.api.router import api_router
```
> Lấy `api_router` từ file `src/app/api/router.py`.  
> `app.api.router` là đường dẫn module: thư mục `app` → thư mục `api` → file `router.py`.  
> `api_router` là object chứa toàn bộ các route (URL) của dự án.

```python
from app.middleware.request_id import RequestIdMiddleware
```
> Lấy class `RequestIdMiddleware` — middleware để gắn ID duy nhất vào mỗi request.

```python
app = FastAPI(title="Document Ingestion Pipeline", version="0.1.0")
```
> Tạo object ứng dụng FastAPI.  
> `title` và `version` hiển thị trên trang tài liệu tự động (`/docs`).  
> Biến `app` này là thứ Uvicorn (server) sẽ chạy.

```python
app.add_middleware(RequestIdMiddleware)
```
> Đăng ký middleware vào ứng dụng.  
> Middleware là lớp "bọc ngoài" — **mọi request** đều đi qua đây trước khi vào route handler.

```python
app.include_router(api_router)
```
> Gắn tất cả các route trong `api_router` vào ứng dụng.  
> Sau dòng này, `/health`, `/ready`, `/ingest/chunk`, `/ingest/run` đều hoạt động.

---

## 3. `api/router.py`

File này **ghép các router con** lại thành một router chính.

```python
from fastapi import APIRouter
```
> `APIRouter` giống như một ứng dụng mini — có thể định nghĩa route, rồi gắn vào `FastAPI` chính.  
> Dùng để chia nhỏ code thay vì viết tất cả vào `main.py`.

```python
from app.api.routes.health import router as health_router
```
> Lấy `router` từ file `health.py` và **đặt tên lại** thành `health_router`.  
> `as health_router` — đặt bí danh để tránh xung đột tên khi import nhiều router.

```python
from app.api.routes.ingest import router as ingest_router
```
> Tương tự — lấy router của module ingestion.

```python
api_router = APIRouter()
```
> Tạo một router tổng hợp rỗng.

```python
api_router.include_router(health_router)
```
> Gắn tất cả route từ `health_router` vào `api_router`.  
> Sau dòng này, `api_router` có: `/health`, `/health/detailed`, `/ready`.

```python
api_router.include_router(ingest_router)
```
> Gắn thêm route từ `ingest_router`.  
> Sau dòng này, `api_router` có thêm: `/ingest/chunk`, `/ingest/run`.

---

## 4. `api/routes/health.py`

File này định nghĩa 3 endpoint kiểm tra sức khoẻ của service.

```python
from fastapi import APIRouter, HTTPException, status
```
> - `APIRouter` — tạo nhóm route (đã giải thích trên).  
> - `HTTPException` — dùng để trả về lỗi HTTP có mã status cụ thể.  
> - `status` — object chứa các hằng số HTTP status code, ví dụ `status.HTTP_200_OK = 200`.

```python
from app.controllers.health_controller import get_detailed_health, get_liveness, get_readiness
```
> Lấy 3 hàm xử lý logic từ controller. Route chỉ nhận request rồi gọi hàm này — không tự xử lý.

```python
router = APIRouter(tags=["system"])
```
> Tạo router không có prefix (không có tiền tố URL chung).  
> `tags=["system"]` — nhóm các route này dưới nhãn "system" trên trang `/docs`.

```python
@router.get("/health", status_code=status.HTTP_200_OK)
```
> `@router.get(...)` là **decorator** — nó đăng ký hàm bên dưới như một route `GET`.  
> `"/health"` — URL pattern. Client gọi `GET http://host:8000/health` sẽ vào đây.  
> `status_code=status.HTTP_200_OK` — luôn trả về HTTP 200 nếu không có lỗi.

```python
def health() -> dict[str, str]:
```
> Định nghĩa hàm `health`.  
> `-> dict[str, str]` — **type hint** cho biết hàm trả về kiểu gì: một dict với cả key lẫn value đều là string.  
> FastAPI dùng type hint này để **tự động tạo tài liệu** và serialize JSON.

```python
    return get_liveness()
```
> Gọi hàm từ controller và trả kết quả về luôn. Route không làm gì thêm.

```python
@router.get("/health/detailed", status_code=status.HTTP_200_OK)
def health_detailed() -> dict[str, object]:
    return get_detailed_health()
```
> Route chi tiết hơn, trả về latency và trạng thái từng dependency.  
> `dict[str, object]` — value có thể là bất kỳ kiểu nào (bool, float, str...).

```python
@router.get("/ready", status_code=status.HTTP_200_OK)
def ready() -> dict[str, object]:
    payload = get_readiness()
    if payload["status"] != "ok":
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=payload
        )
    return payload
```
> Route này **có logic bổ sung**: nếu readiness check thất bại → trả về HTTP 503.  
> `payload["status"]` — truy cập giá trị trong dict theo key `"status"`.  
> `raise HTTPException(...)` — `raise` dừng hàm ngay lập tức và ném ra một lỗi.  
> `HTTPException` với `status_code=503` khiến FastAPI trả về response lỗi thay vì 200.  
> `detail=payload` — gắn thông tin chi tiết vào body của response lỗi.

---

## 5. `api/routes/ingest.py`

File này định nghĩa 2 endpoint xử lý tài liệu.

```python
from __future__ import annotations
```
> Dòng này bật tính năng **postponed evaluation of annotations** — cho phép dùng type hint như `list[str]` thay vì `List[str]` trên Python 3.9 trở xuống.  
> Phải đặt ở **dòng đầu tiên** của file.

```python
from fastapi import APIRouter, status
```
> Lấy `APIRouter` và `status` từ FastAPI.

```python
from app.controllers.ingest_controller import chunk_text, run_ingestion
```
> Lấy 2 hàm business logic từ controller.

```python
from app.schemas.chunking import ChunkRequest, ChunkResponse
```
> Lấy 2 schema Pydantic:  
> - `ChunkRequest` — kiểu dữ liệu cho request body (input).  
> - `ChunkResponse` — kiểu dữ liệu cho response (output).

```python
router = APIRouter(prefix="/ingest", tags=["ingestion"])
```
> `prefix="/ingest"` — **tiền tố URL**: mọi route trong router này đều bắt đầu bằng `/ingest`.  
> Nên route `"/chunk"` bên dưới thực ra là `/ingest/chunk`.

```python
@router.post(
    "/chunk",
    response_model=ChunkResponse,
    status_code=status.HTTP_200_OK,
    summary="Chia nhỏ văn bản (Chunking)",
    description=(...),
)
```
> `@router.post` — đăng ký route `POST /ingest/chunk`.  
> `response_model=ChunkResponse` — FastAPI sẽ **tự động validate và serialize** output theo schema này. Nếu hàm trả về thêm trường nào không có trong `ChunkResponse`, FastAPI sẽ bỏ qua.  
> `summary`, `description` — hiển thị trên trang `/docs`.

```python
def chunk_document(body: ChunkRequest) -> ChunkResponse:
```
> Tham số `body: ChunkRequest` — FastAPI thấy type hint này, biết phải **đọc request body JSON** và chuyển thành object `ChunkRequest`. Nếu JSON không hợp lệ → tự động trả lỗi 422.

```python
    return chunk_text(body)
```
> Chuyển toàn bộ xử lý sang controller.

```python
@router.post(
    "/run",
    status_code=status.HTTP_200_OK,
    ...
)
def ingest_run() -> dict:
    return run_ingestion()
```
> Route `POST /ingest/run` không có `response_model` nên trả về dict thô.  
> Hàm này không nhận tham số — không cần request body.

---

## 6. `middleware/request_id.py`

Middleware này **gắn một ID duy nhất** vào mỗi request để dễ theo dõi log.

```python
from __future__ import annotations
```
> Bật type annotation hiện đại (đã giải thích ở file trên).

```python
from uuid import uuid4
```
> `uuid` — thư viện tạo ID duy nhất toàn cầu (UUID — Universally Unique Identifier).  
> `uuid4()` tạo UUID ngẫu nhiên, ví dụ: `"550e8400-e29b-41d4-a716-446655440000"`.

```python
from starlette.middleware.base import BaseHTTPMiddleware
```
> `starlette` là framework nền tảng mà FastAPI xây dựng trên đó.  
> `BaseHTTPMiddleware` là class base — ta kế thừa nó để tạo middleware tùy chỉnh.

```python
from starlette.requests import Request
from starlette.responses import Response
```
> `Request` — đại diện cho HTTP request đến.  
> `Response` — đại diện cho HTTP response sẽ gửi đi.

```python
class RequestIdMiddleware(BaseHTTPMiddleware):
```
> Định nghĩa class middleware của chúng ta, **kế thừa** từ `BaseHTTPMiddleware`.  
> Kế thừa (`BaseHTTPMiddleware`) nghĩa là class con nhận toàn bộ hành vi của class cha, rồi có thể ghi đè (override) một số hàm.

```python
    async def dispatch(self, request: Request, call_next) -> Response:
```
> `async def` — hàm **bất đồng bộ** (async/await). FastAPI và Starlette hoạt động theo mô hình async để xử lý nhiều request cùng lúc mà không chặn nhau.  
> `dispatch` là hàm bắt buộc khi kế thừa `BaseHTTPMiddleware` — mọi request đều đi qua đây.  
> `self` — tham chiếu đến chính object middleware (quy tắc của Python: hàm trong class luôn có `self` đầu tiên).  
> `request: Request` — object chứa toàn bộ thông tin request.  
> `call_next` — một **hàm callback** — gọi nó để tiếp tục xử lý request (đến route handler).

```python
        request_id = request.headers.get("X-Request-ID") or str(uuid4())
```
> `request.headers.get("X-Request-ID")` — đọc header `X-Request-ID` từ request của client.  
> `.get(key)` trả về `None` nếu header không tồn tại (thay vì báo lỗi như `.headers["key"]`).  
> `... or str(uuid4())` — nếu `None` (header không có) thì tạo UUID mới.  
> `str(...)` — chuyển UUID object thành chuỗi văn bản.

```python
        request.state.request_id = request_id
```
> `request.state` là một không gian lưu trữ tạm thời gắn với request — có thể lưu bất kỳ gì.  
> Lưu ID ở đây để các handler sau có thể đọc nếu cần.

```python
        response = await call_next(request)
```
> `await` — chờ hàm async hoàn thành.  
> `call_next(request)` — gọi "phần tiếp theo" của pipeline (route handler thực sự).  
> Sau `await`, `response` chứa kết quả từ route handler.

```python
        response.headers["X-Request-ID"] = request_id
        return response
```
> Gắn ID vào **response headers** — client sẽ nhận được ID này và có thể dùng để tra cứu log.  
> `return response` — trả response về cho client.

---

## 7. `controllers/health_controller.py`

File này chứa logic kiểm tra sức khoẻ của các external service.

```python
from __future__ import annotations

import json
import time
from dataclasses import asdict
from urllib.error import URLError
from urllib.request import urlopen
```
> - `json` — thư viện parse/tạo JSON.  
> - `time` — thư viện đo thời gian.  
> - `asdict` — chuyển một `dataclass` object thành `dict` (dùng để serialize `Settings`).  
> - `URLError` — kiểu lỗi khi kết nối mạng thất bại.  
> - `urlopen` — hàm gửi HTTP request (có sẵn trong Python, không cần cài thêm).

```python
from app.core.config import Settings, settings
```
> Lấy cả **class** `Settings` (để dùng làm type hint) lẫn **object** `settings` (giá trị thực).

```python
def get_liveness() -> dict[str, str]:
    return {"status": "ok"}
```
> Hàm đơn giản nhất — chỉ trả về `{"status": "ok"}`.  
> Nếu server còn chạy mà gọi được hàm này → đã chứng minh service còn sống.

```python
def _check_http(url: str) -> tuple[bool, str, object | None]:
```
> Tên bắt đầu bằng `_` — quy ước Python: hàm **nội bộ**, không dùng từ ngoài file.  
> Trả về **tuple** (bộ 3 giá trị): `(thành_công: bool, thông_báo: str, body: object|None)`.  
> `object | None` — kiểu union: hoặc là object bất kỳ, hoặc là `None`.

```python
    try:
        with urlopen(url, timeout=3) as response:
```
> `try:` — bắt đầu khối thử — nếu có lỗi → nhảy xuống `except`.  
> `with ... as response:` — **context manager**: tự động đóng kết nối khi ra khỏi khối `with`.  
> `urlopen(url, timeout=3)` — gửi GET request đến `url`, timeout sau 3 giây.

```python
            body = response.read().decode("utf-8")
```
> `response.read()` — đọc toàn bộ body response (kiểu bytes).  
> `.decode("utf-8")` — chuyển bytes thành chuỗi văn bản.

```python
            if 200 <= response.status < 300:
                return True, "ok", body
            return False, f"unexpected status {response.status}", body
```
> Status code 2xx là thành công.  
> `f"..."` — **f-string**: chuỗi có nhúng biểu thức Python, `{response.status}` được thay bằng giá trị thực.

```python
    except URLError as exc:
        return False, str(exc.reason), None
    except Exception as exc:
        return False, str(exc), None
```
> `except URLError as exc:` — bắt lỗi kết nối mạng, lưu vào biến `exc`.  
> `str(exc.reason)` — chuyển lý do lỗi thành chuỗi.  
> `except Exception as exc:` — bắt mọi loại lỗi khác (lưới an toàn cuối cùng).

```python
def _ollama_model_available(payload: object, model_name: str) -> tuple[bool, str]:
```
> Kiểm tra xem model cụ thể có trong danh sách model Ollama đã tải không.

```python
    if not isinstance(payload, str) or not payload:
        return False, "empty model list"
```
> `isinstance(payload, str)` — kiểm tra `payload` có phải kiểu `str` không.  
> `not payload` — `True` nếu chuỗi rỗng `""`.  
> Nếu một trong hai thất bại → trả về `False`.

```python
    try:
        data = json.loads(payload)
    except json.JSONDecodeError:
        return False, "invalid model list response"
```
> `json.loads(payload)` — parse chuỗi JSON thành dict Python.  
> Nếu chuỗi không phải JSON hợp lệ → `JSONDecodeError` → trả về False.

```python
    models = data.get("models", []) if isinstance(data, dict) else []
```
> Biểu thức điều kiện inline (ternary expression): `A if điều_kiện else B`.  
> `data.get("models", [])` — lấy danh sách models, mặc định là list rỗng nếu không có key.

```python
    for model in models:
        if not isinstance(model, dict):
            continue
        full_name: str = model.get("name", "")
        if full_name == model_name or full_name.startswith(f"{model_name}:"):
            return True, "ok"
    return False, f"model '{model_name}' not found"
```
> `for model in models:` — duyệt từng phần tử trong list.  
> `continue` — bỏ qua phần tử hiện tại, tiếp tục vòng lặp.  
> `full_name.startswith(f"{model_name}:")` — kiểm tra chuỗi bắt đầu bằng gì.  
> Ví dụ: `"llama3.2:latest".startswith("llama3.2:")` → `True`.  
> Vòng lặp xong mà chưa `return` → model không tồn tại → `return False`.

```python
def _check_http_latency(url: str) -> tuple[bool, str, float]:
```
> Tương tự `_check_http` nhưng **đo thêm thời gian phản hồi** (latency) tính bằng ms.

```python
    t0 = time.monotonic()
```
> `time.monotonic()` — đọc đồng hồ hệ thống (tính bằng giây, độ chính xác rất cao).  
> "Monotonic" nghĩa là luôn tăng — không bị ảnh hưởng bởi việc người dùng chỉnh giờ máy.

```python
        latency_ms = (time.monotonic() - t0) * 1000
```
> Lấy thời điểm hiện tại trừ thời điểm bắt đầu → số giây → nhân 1000 → số millisecond.

```python
def get_detailed_health(config: Settings = settings) -> dict[str, object]:
```
> Tham số `config: Settings = settings` — nếu không truyền `config` → dùng `settings` toàn cục.  
> Pattern này giúp **dễ test**: test có thể truyền config giả vào.

```python
    qdrant_ok, qdrant_msg, qdrant_ms = _check_http_latency(
        f"{config.qdrant_url}/healthz"
    )
```
> **Tuple unpacking** — `_check_http_latency` trả về tuple 3 giá trị → gán ngay vào 3 biến.  
> `f"{config.qdrant_url}/healthz"` — nối URL + path: `"http://qdrant:6333/healthz"`.

```python
    overall = "ok" if qdrant_ok and ollama_ok else "degraded"
```
> Ternary: nếu cả hai `True` → `"ok"`, ngược lại → `"degraded"`.

```python
def get_readiness(config: Settings = settings) -> dict[str, object]:
    qdrant_ok, qdrant_message, _ = _check_http(f"{config.qdrant_url}/healthz")
```
> `_` — quy ước Python: biến "rác", không quan tâm đến giá trị thứ 3 (body).  
> Đây là cách bỏ qua 1 phần của tuple khi unpack.

```python
    ollama_ok, ollama_message, ollama_payload = _check_http(
        f"{config.ollama_url}/api/tags"
    )
    model_ok, model_message = _ollama_model_available(ollama_payload, config.model_name)
```
> `/api/tags` — endpoint của Ollama trả về danh sách model đã tải.

```python
    ready = qdrant_ok and ollama_ok and model_ok
```
> `and` — tất cả phải `True` thì `ready` mới là `True`.

```python
    return {
        ...
        "config": asdict(config),
    }
```
> `asdict(config)` — chuyển `Settings` dataclass thành dict để serialize JSON.

---

## 8. `controllers/ingest_controller.py`

File này điều phối toàn bộ logic xử lý tài liệu.

```python
import time
```
> Dùng để đo thời gian thực thi.

```python
from app.clients.qdrant_client import QdrantClient, QdrantPoint, make_point_id
from app.core.config import settings
from app.schemas.chunking import ChunkItem, ChunkRequest, ChunkResponse
from app.services.chunking_service import Chunker
from app.services.embedding_service import OllamaEmbedder
from app.services.reader_service import FolderReader
```
> Import tất cả công cụ cần dùng từ các module khác.  
> Đây là nơi **kết nối** tất cả các service lại với nhau.

```python
def chunk_text(request: ChunkRequest) -> ChunkResponse:
```
> Nhận `ChunkRequest` (Pydantic object đã validate) → trả về `ChunkResponse`.

```python
    effective_chunk_size = request.chunk_size if request.chunk_size is not None else settings.chunk_size
```
> `is not None` — kiểm tra có giá trị không (khác `None`).  
> Logic: nếu client truyền `chunk_size` → dùng của client, không thì dùng giá trị trong `.env`.  
> Đây là cơ chế **override per-request**.

```python
    chunker = Chunker(
        chunk_size=effective_chunk_size,
        chunk_overlap=effective_chunk_overlap,
    )
```
> Tạo object `Chunker` với tham số được truyền theo tên (keyword argument).  
> Mỗi lần gọi `/ingest/chunk` tạo một `Chunker` mới — stateless, không có side effect.

```python
    result = chunker.split(text=request.text, source=request.source or "")
```
> `request.source or ""` — nếu `source` là `None` hoặc `""` → dùng chuỗi rỗng `""`.

```python
    chunk_items = [
        ChunkItem(
            index=c.index,
            text=c.text,
            size=c.size,
            char_start=c.char_start,
            char_end=c.char_end,
        )
        for c in result.chunks
    ]
```
> **List comprehension** — cách ngắn gọn tạo list mới từ list cũ.  
> Tương đương với:
> ```python
> chunk_items = []
> for c in result.chunks:
>     chunk_items.append(ChunkItem(index=c.index, ...))
> ```
> Chuyển từng `ChunkData` (internal) → `ChunkItem` (Pydantic, để serialize ra JSON).

```python
    return ChunkResponse(
        source=result.source,
        chunk_size=result.chunk_size,
        chunk_overlap=result.chunk_overlap,
        total_chunks=result.total_chunks,
        chunks=chunk_items,
    )
```
> Tạo và trả về `ChunkResponse` — FastAPI sẽ serialize thành JSON.

```python
def run_ingestion() -> dict:
    t0 = time.monotonic()
```
> Bắt đầu đo thời gian.

```python
    reader   = FolderReader(settings.ingest_folder)
    embedder = OllamaEmbedder()
    client   = QdrantClient()
```
> Khởi tạo 3 công cụ. Khoảng trắng canh đều (alignment) — chỉ là style, không ảnh hưởng code.

```python
    files = reader.read_all()
    client.ensure_collection()
```
> Đọc tất cả file. Đảm bảo collection Qdrant tồn tại trước khi upsert.

```python
    total_chunks = 0
    errors: list[dict] = []
```
> Khởi tạo bộ đếm và danh sách lỗi.  
> `errors: list[dict] = []` — type hint + giá trị ban đầu. List rỗng `[]`.

```python
    for doc_file in files:
        try:
            ...
            client.upsert(points)
            total_chunks += len(points)
        except Exception as exc:
            errors.append({"source": doc_file.source, "error": str(exc)})
```
> `for ... in files:` — duyệt từng file.  
> `try/except` bọc quanh xử lý từng file — nếu 1 file lỗi, ghi vào `errors` rồi **tiếp tục** file tiếp theo.  
> `total_chunks += len(points)` — tương đương `total_chunks = total_chunks + len(points)`.  
> `len(points)` — độ dài của list `points`.

```python
    elapsed_ms = round((time.monotonic() - t0) * 1000, 2)
```
> `round(số, 2)` — làm tròn đến 2 chữ số thập phân.

```python
    status = "completed" if not errors else "partial"
```
> `not errors` — `True` nếu list `errors` rỗng (không có lỗi nào).

---

## 9. `services/reader_service.py`

File này đọc file văn bản từ ổ đĩa.

```python
from pathlib import Path
```
> `pathlib.Path` — cách hiện đại để làm việc với đường dẫn file trong Python.  
> Tốt hơn dùng chuỗi văn bản thông thường vì có nhiều method tiện lợi.

```python
SUPPORTED_EXTENSIONS = {".txt", ".md"}
```
> Định nghĩa **hằng số** — tên viết HOA là quy ước Python cho hằng số.  
> `{...}` — đây là **set** (tập hợp), không phải dict. Set tìm kiếm phần tử nhanh hơn list.

```python
@dataclass
class DocumentFile:
    source: str
    content: str
```
> Kiểu dữ liệu đơn giản chứa 2 trường: đường dẫn file và nội dung.  
> `@dataclass` tự tạo `__init__` → có thể viết `DocumentFile(source="...", content="...")`.

```python
class FolderReader:
    def __init__(self, folder: str) -> None:
        self.folder = Path(folder)
```
> `__init__` — **constructor**: chạy ngay khi tạo object (`FolderReader("/path")`).  
> `self.folder` — lưu giá trị vào object để các hàm khác có thể dùng.  
> `Path(folder)` — chuyển chuỗi đường dẫn thành object `Path`.  
> `-> None` — hàm không trả về gì.

```python
    def read_all(self) -> list[DocumentFile]:
        docs: list[DocumentFile] = []
        if not self.folder.exists():
            return docs
```
> Nếu thư mục không tồn tại → trả về list rỗng luôn, không báo lỗi.

```python
        for path in sorted(self.folder.rglob("*")):
```
> `rglob("*")` — **recursive glob**: tìm tất cả file/thư mục con đệ quy.  
> `"*"` — pattern khớp mọi tên.  
> `sorted(...)` — sắp xếp theo tên để thứ tự xử lý nhất quán.

```python
            if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS:
```
> `path.is_file()` — kiểm tra đây là file (không phải thư mục).  
> `path.suffix` — phần đuôi mở rộng: `".txt"`, `".md"`.  
> `.lower()` — chuyển thành chữ thường (xử lý trường hợp `.TXT`, `.MD`).  
> `in SUPPORTED_EXTENSIONS` — kiểm tra có trong set không.

```python
                try:
                    content = path.read_text(encoding="utf-8")
                    docs.append(
                        DocumentFile(
                            source=str(path.relative_to(self.folder)),
                            content=content,
                        )
                    )
                except Exception:
                    pass
```
> `path.read_text(encoding="utf-8")` — đọc toàn bộ nội dung file thành chuỗi.  
> `path.relative_to(self.folder)` — lấy đường dẫn **tương đối** so với folder gốc.  
> Ví dụ: `/app/data/inbox/sub/file.txt` → `sub/file.txt`.  
> `pass` — không làm gì (bỏ qua file lỗi hoàn toàn).

---

## 10. `services/chunking_service.py`

File phức tạp nhất — xử lý việc chia văn bản thành các đoạn nhỏ.

```python
from __future__ import annotations

from dataclasses import dataclass, field
```
> `field` — dùng để khai báo giá trị mặc định phức tạp trong dataclass (như list).

```python
from langchain_core.documents import Document
from langchain_text_splitters import (
    CharacterTextSplitter,
    NLTKTextSplitter,
    RecursiveCharacterTextSplitter,
)
```
> Import 3 chiến lược chia văn bản từ thư viện LangChain.

```python
class LangChainMultiChunker:
```
> Class nội bộ — wrapper quanh LangChain, ẩn chi tiết khởi tạo splitter.

```python
    def __init__(
        self,
        chunk_size: int = 500,
        chunk_overlap: int = 50,
        strategy: str = "recursive",
    ) -> None:
```
> Tham số có **giá trị mặc định** — có thể gọi `LangChainMultiChunker()` không cần truyền gì.

```python
        if chunk_size <= 0:
            raise ValueError("chunk_size phải > 0")
        if chunk_overlap < 0:
            raise ValueError("chunk_overlap phải >= 0")
        if chunk_overlap >= chunk_size:
            raise ValueError("chunk_overlap phải nhỏ hơn chunk_size")
```
> **Validation thủ công** — kiểm tra đầu vào, `raise ValueError(...)` nếu sai.  
> `ValueError` là kiểu exception phù hợp khi giá trị không hợp lệ.

```python
        self.strategy = strategy.lower()
```
> `.lower()` — chuẩn hoá về chữ thường để so sánh không phân biệt hoa/thường.  
> `"Recursive"` và `"recursive"` đều hoạt động.

```python
        if self.strategy == "fixed":
            self.splitter = CharacterTextSplitter(
                separator="",
                chunk_size=self.chunk_size,
                chunk_overlap=self.chunk_overlap,
            )
        elif self.strategy == "semantic":
            try:
                self.splitter = NLTKTextSplitter(...)
            except Exception as e:
                print(f"Warning: ...")
                self.splitter = RecursiveCharacterTextSplitter(...)
        else:
            self.splitter = RecursiveCharacterTextSplitter(
                separators=["\n\n", "\n", ". ", " "],
                ...
            )
```
> `if / elif / else` — rẽ nhánh theo chiến lược.  
> `separator=""` trong `CharacterTextSplitter` — ép cắt đúng tại vị trí ký tự, không tìm ranh giới từ.  
> `separators=["\n\n", "\n", ". ", " "]` — `RecursiveCharacterTextSplitter` thử cắt theo thứ tự ưu tiên: đoạn văn → dòng → câu → từ.

```python
    def split(self, text: str, source: str = "") -> list[Document]:
        if not text or not text.strip():
            return []
```
> `not text` — `True` nếu `text` là `None` hoặc `""`.  
> `text.strip()` — xóa khoảng trắng đầu/cuối. Nếu sau khi strip vẫn rỗng → trả về list rỗng.

```python
        chunks = self.splitter.split_text(text.strip())
        documents = [
            Document(page_content=chunk, metadata={"source": source})
            for chunk in chunks
        ]
        return documents
```
> `self.splitter.split_text(...)` — gọi hàm của LangChain, trả về `list[str]`.  
> Bọc mỗi chuỗi vào `Document` với metadata.

```python
@dataclass
class ChunkData:
    index: int
    text: str
    size: int
    char_start: int
    char_end: int
```
> Kiểu dữ liệu nội bộ đại diện cho 1 chunk sau khi tính vị trí.

```python
@dataclass
class SplitResult:
    source: str
    chunk_size: int
    chunk_overlap: int
    total_chunks: int
    chunks: list[ChunkData] = field(default_factory=list)
```
> `field(default_factory=list)` — giá trị mặc định của `chunks` là list rỗng `[]`.  
> Phải dùng `field(default_factory=...)` thay vì `= []` trong dataclass — vì `[]` mutable sẽ bị chia sẻ giữa các object (Python gotcha nổi tiếng).

```python
class Chunker:
    """Thin wrapper around LangChainMultiChunker returning structured SplitResult."""
```
> `"""..."""` — **docstring**: mô tả ngắn mục đích của class. Python dùng cú pháp này, không phải `//` hay `/* */`.

```python
    def split(self, text: str, source: str = "") -> SplitResult:
        docs = self._inner.split(text, source)
        stripped = text.strip()
        chunks: list[ChunkData] = []
        search_start = 0
        for i, doc in enumerate(docs):
```
> `enumerate(docs)` — duyệt list nhưng lấy cả **index** lẫn **giá trị**: `i=0, doc=...`, `i=1, doc=...`...

```python
            chunk_text = doc.page_content
            pos = stripped.find(chunk_text, search_start)
            if pos == -1:
                pos = search_start
```
> `stripped.find(chunk_text, search_start)` — tìm vị trí xuất hiện đầu tiên của `chunk_text` trong `stripped`, **bắt đầu từ** `search_start`.  
> Trả về `-1` nếu không tìm thấy (LangChain có thể strip/normalize whitespace).

```python
            char_end = pos + len(chunk_text)
            chunks.append(
                ChunkData(
                    index=i,
                    text=chunk_text,
                    size=len(chunk_text),
                    char_start=pos,
                    char_end=char_end,
                )
            )
            search_start = max(search_start, char_end - self.chunk_overlap)
```
> `max(a, b)` — lấy giá trị lớn hơn trong hai giá trị.  
> `search_start = char_end - overlap` — chunk tiếp theo bắt đầu tìm từ điểm gần ranh giới (trừ đi phần overlap).

---

## 11. `services/embedding_service.py`

File này giao tiếp với Ollama để tạo vector embedding.

```python
import json
from urllib.error import URLError
from urllib.request import Request, urlopen
```
> - `json` — encode/decode JSON.  
> - `URLError` — lỗi mạng.  
> - `Request` — đại diện cho 1 HTTP request (có thể cài thêm headers, method...).  
> - `urlopen` — gửi request, nhận response.

```python
class OllamaEmbedder:
    def __init__(self) -> None:
        self.base_url = settings.ollama_url
        self.model = settings.model_name
```
> Đọc URL và tên model từ `settings` khi khởi tạo.

```python
    def embed(self, text: str) -> list[float]:
```
> Nhận văn bản → trả về danh sách số thực (vector embedding).

```python
        payload = json.dumps({"model": self.model, "prompt": text}).encode()
```
> `json.dumps(dict)` — chuyển dict Python thành **chuỗi JSON**.  
> `.encode()` — chuyển chuỗi thành **bytes** (HTTP cần gửi bytes, không phải str).

```python
        req = Request(
            f"{self.base_url}/api/embeddings",
            data=payload,
            headers={"Content-Type": "application/json"},
        )
```
> Tạo HTTP request:  
> - URL: `http://ollama:11434/api/embeddings`  
> - `data=payload` — body của request (vì có data → tự động thành POST).  
> - `headers` — báo cho server biết body là JSON.

```python
        try:
            with urlopen(req, timeout=60) as resp:
                data = json.loads(resp.read().decode())
            embedding: list[float] = data["embedding"]
            return embedding
        except (URLError, KeyError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Ollama embedding failed: {exc}") from exc
```
> `timeout=60` — 60 giây timeout (embedding tốn thời gian hơn health check).  
> `data["embedding"]` — đọc giá trị theo key. Nếu key không tồn tại → `KeyError`.  
> `except (URLError, KeyError, json.JSONDecodeError)` — bắt nhiều loại lỗi cùng lúc bằng tuple.  
> `raise RuntimeError(...) from exc` — ném lỗi mới nhưng **giữ lại** lỗi gốc trong chain.  
> `from exc` — giúp debugger thấy cả lỗi gốc lẫn lỗi mới.

---

## 12. `clients/qdrant_client.py`

File này giao tiếp với Qdrant vector database.

```python
import uuid
from dataclasses import dataclass, field
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
```
> - `uuid` — tạo ID duy nhất.  
> - `Any` — type hint "bất kỳ kiểu nào" (từ module `typing`).  
> - `HTTPError` — lỗi HTTP có mã status (404, 500...) — khác `URLError` là lỗi kết nối.

```python
@dataclass
class QdrantPoint:
    id: str
    vector: list[float]
    payload: dict[str, Any] = field(default_factory=dict)
```
> Đại diện cho 1 điểm trong Qdrant: ID + vector + metadata.  
> `field(default_factory=dict)` — giá trị mặc định là dict rỗng `{}`.

```python
def make_point_id(source: str, chunk_index: int) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{source}:{chunk_index}"))
```
> `uuid.uuid5(namespace, name)` — tạo UUID **deterministic**: cùng input luôn cho cùng UUID.  
> Khác `uuid4()` là ngẫu nhiên.  
> `uuid.NAMESPACE_URL` — hằng số namespace chuẩn (chỉ là seed, không liên quan gì đến URL thực).  
> Input: `"sample.txt:0"` → luôn ra cùng một UUID → upsert lần 2 ghi đè lần 1 (idempotent).

```python
class QdrantClient:
    def __init__(self) -> None:
        self.base_url = settings.qdrant_url
        self.collection = settings.collection_name
        self.vector_size = settings.vector_size
```
> Lưu cấu hình khi khởi tạo.

```python
    def _request(self, method: str, path: str, body: dict | None = None) -> dict:
        url = f"{self.base_url}{path}"
        data = json.dumps(body).encode() if body is not None else None
```
> `dict | None = None` — tham số có thể là dict hoặc None, mặc định là None.  
> `json.dumps(body).encode() if body is not None else None` — ternary: chỉ encode nếu có body.

```python
        req = Request(url, data=data, method=method)
        req.add_header("Content-Type", "application/json")
        with urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode())
```
> `Request(..., method=method)` — chỉ định method rõ ràng: `"GET"`, `"PUT"`, `"POST"`.  
> `req.add_header(...)` — thêm header sau khi tạo Request.

```python
    def ensure_collection(self) -> None:
        try:
            self._request("GET", f"/collections/{self.collection}")
        except HTTPError as exc:
            if exc.code == 404:
                self._request(
                    "PUT",
                    f"/collections/{self.collection}",
                    {
                        "vectors": {
                            "size": self.vector_size,
                            "distance": "Cosine",
                        }
                    },
                )
            else:
                raise
        except URLError as exc:
            raise RuntimeError(f"Qdrant unreachable: {exc.reason}") from exc
```
> Logic:  
> - Thử GET collection.  
> - Nếu Qdrant trả HTTP 404 (không tìm thấy) → tạo mới bằng PUT.  
> - Nếu lỗi HTTP khác (500...) → `raise` ném lại lỗi gốc.  
> - Nếu không kết nối được (URLError) → bọc vào `RuntimeError` rõ ràng hơn.  
> `"distance": "Cosine"` — dùng cosine similarity để so sánh vector (phù hợp với embedding ngôn ngữ).

```python
    def upsert(self, points: list[QdrantPoint]) -> None:
        if not points:
            return
        payload = {
            "points": [
                {"id": p.id, "vector": p.vector, "payload": p.payload}
                for p in points
            ]
        }
```
> `if not points: return` — thoát sớm nếu list rỗng, không gửi request vô nghĩa.  
> List comprehension tạo list dict từ list `QdrantPoint`.

```python
        try:
            self._request("PUT", f"/collections/{self.collection}/points", payload)
        except (HTTPError, URLError) as exc:
            raise RuntimeError(f"Qdrant upsert failed: {exc}") from exc
```
> PUT idempotent: gửi cùng data nhiều lần → kết quả giống nhau.

---

## 13. `schemas/chunking.py`

File này định nghĩa **hình dạng của request và response** cho chunking API.

```python
from typing import List, Optional

from pydantic import BaseModel, Field, model_validator
```
> - `List`, `Optional` — type hints từ `typing` (Python 3.8 cần, 3.9+ có thể dùng `list`, `X | None`).  
> - `BaseModel` — class base của Pydantic: kế thừa nó → tự động validate dữ liệu.  
> - `Field` — khai báo trường với metadata (mô tả, ràng buộc, ví dụ...).  
> - `model_validator` — decorator cho custom validator chạy sau khi Pydantic xử lý.

```python
class ChunkRequest(BaseModel):
    text: str = Field(
        ...,
        min_length=1,
        description="Nội dung văn bản cần chia nhỏ.",
        examples=["Đây là một đoạn văn bản mẫu..."],
    )
```
> `BaseModel` — kế thừa từ Pydantic: khi nhận JSON, Pydantic tự validate và tạo object.  
> `Field(...)` — dấu `...` (Ellipsis) nghĩa là **bắt buộc** phải có.  
> `min_length=1` — text không được rỗng.  
> `examples` — hiển thị trên `/docs`.

```python
    source: Optional[str] = Field(
        default="",
        description="...",
    )
```
> `Optional[str]` — giá trị có thể là `str` hoặc `None`.  
> `default=""` — nếu không truyền → mặc định là chuỗi rỗng.

```python
    chunk_size: Optional[int] = Field(
        default=None,
        gt=0,
        ...
    )
```
> `gt=0` — "greater than 0": Pydantic validate `chunk_size > 0` tự động.  
> `default=None` — không truyền → `None` (sẽ dùng giá trị từ settings).

```python
    chunk_overlap: Optional[int] = Field(
        default=None,
        ge=0,
        ...
    )
```
> `ge=0` — "greater than or equal to 0": `chunk_overlap >= 0`.

```python
    @model_validator(mode="after")
    def validate_overlap_lt_size(self) -> "ChunkRequest":
```
> `@model_validator(mode="after")` — validator này chạy **sau** khi Pydantic đã parse và validate từng trường riêng lẻ.  
> `mode="after"` — nhận `self` là object đã được khởi tạo (không phải raw data).  
> `-> "ChunkRequest"` — chuỗi trong quotes là **forward reference**: dùng khi type chưa được định nghĩa đầy đủ.

```python
        size = self.chunk_size
        overlap = self.chunk_overlap
        if size is not None and overlap is not None:
            if overlap >= size:
                raise ValueError(
                    f"chunk_overlap ({overlap}) phải nhỏ hơn chunk_size ({size})."
                )
        return self
```
> Chỉ validate khi **cả hai** được truyền vào (không None).  
> Phải `return self` trong `mode="after"` validator.  
> Pydantic bắt `ValueError` và chuyển thành response lỗi 422 tự động.

```python
class ChunkItem(BaseModel):
    index: int = Field(..., description="Số thứ tự chunk (bắt đầu từ 0).")
    text: str = Field(..., description="Nội dung text của chunk.")
    size: int = Field(..., description="Số ký tự của chunk.")
    char_start: int = Field(..., description="Vị trí ký tự bắt đầu trong văn bản gốc.")
    char_end: int = Field(..., description="Vị trí ký tự kết thúc trong văn bản gốc.")
```
> Tất cả trường đều bắt buộc (`...`).  
> Không có `default` → Pydantic sẽ báo lỗi nếu thiếu khi tạo object.

```python
class ChunkResponse(BaseModel):
    source: str = Field(..., description="Tên tài liệu gốc.")
    chunk_size: int = Field(..., description="Kích thước chunk đã dùng.")
    chunk_overlap: int = Field(..., description="Overlap đã dùng.")
    total_chunks: int = Field(..., description="Tổng số chunk tạo ra.")
    chunks: List[ChunkItem] = Field(..., description="Danh sách các chunk.")
```
> `List[ChunkItem]` — danh sách các `ChunkItem`.  
> Pydantic tự động serialize list này thành JSON array khi trả về response.

---

## Tổng kết các cú pháp Python quan trọng trong dự án

| Cú pháp | Ví dụ trong dự án | Ý nghĩa |
|---------|------------------|---------|
| `import X` | `import os` | Lấy toàn bộ thư viện |
| `from X import Y` | `from fastapi import FastAPI` | Lấy 1 thứ từ thư viện |
| `from X import Y as Z` | `from app.api.routes.health import router as health_router` | Lấy và đặt tên lại |
| `class Foo:` | `class Settings:` | Định nghĩa kiểu dữ liệu |
| `class Foo(Bar):` | `class RequestIdMiddleware(BaseHTTPMiddleware):` | Kế thừa từ class Bar |
| `@decorator` | `@dataclass`, `@router.get(...)` | Bổ sung tính năng cho class/hàm |
| `def func(x: int) -> str:` | `def embed(self, text: str) -> list[float]:` | Định nghĩa hàm với type hint |
| `async def` | `async def dispatch(...)` | Hàm bất đồng bộ |
| `await` | `response = await call_next(request)` | Chờ kết quả async |
| `self` | `self.folder = Path(folder)` | Tham chiếu đến object hiện tại |
| `f"..."` | `f"{self.base_url}/api/embeddings"` | Chuỗi nhúng biểu thức |
| `a or b` | `request.chunk_size or settings.chunk_size` | Lấy `a` nếu truthy, ngược lại lấy `b` |
| `a if cond else b` | `"ok" if ready else "degraded"` | Ternary expression |
| `[x for x in list]` | `[ChunkItem(...) for c in result.chunks]` | List comprehension |
| `try/except` | Dùng khắp nơi | Bắt lỗi |
| `raise` | `raise ValueError(...)` | Ném lỗi |
| `with ... as x:` | `with urlopen(...) as resp:` | Context manager |
| `a, b = func()` | `ok, msg, ms = _check_http_latency(url)` | Tuple unpacking |
| `_` | `ok, msg, _ = _check_http(url)` | Bỏ qua 1 giá trị khi unpack |
| `is not None` | `if request.chunk_size is not None` | Kiểm tra khác None |
| `not x` | `if not points: return` | Phủ định (False nếu list rỗng) |
| `len(x)` | `len(points)` | Độ dài list/string |
| `x += y` | `total_chunks += len(points)` | Cộng dồn vào biến |
