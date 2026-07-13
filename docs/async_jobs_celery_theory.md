---
title: "Async Jobs với Celery — Lý thuyết & Cách áp dụng"
aliases:
  - Async Jobs Celery
  - Celery Redis Task Queue
  - Ingestion Job System
tags:
  - celery
  - async
  - redis
  - task-queue
  - worker
  - retry
  - rag
  - theory
created: 2026-07-13
---

# Async Jobs với Celery — Lý thuyết & Cách áp dụng

> [!info] Tài liệu này
> Tổng hợp lý thuyết 5 chủ đề cốt lõi của hệ thống xử lý tác vụ bất đồng bộ — [[Celery]] architecture, [[Redis]] broker, task queue pattern, worker lifecycle, retry policy — và chỉ rõ **cách từng khái niệm được áp dụng** vào `Document Ingestion Pipeline`. Đây là phần **learning recap** cho Sprint 3 (Async Jobs + Incremental Indexing).

**Ngăn xếp liên quan:** [[FastAPI]] (producer) · [[Celery]] 5.4.0 (task framework) · [[Redis]] 7 (broker + backend + state store) · [[Qdrant]] (vector DB) · [[Ollama]] (embedding).

#celery #redis/broker #worker/lifecycle #retry

---

## 🧭 Khái niệm nền tảng (đọc trước)

> [!abstract] Mục này dành cho ai mới bắt đầu
> Trước khi vào chi tiết, phần này giải thích các khái niệm cốt lõi **từ số 0** bằng một ví dụ đời thường, rồi mới đến vai trò trong project ở các mục sau.

### Ví dụ xuyên suốt: quán cà phê ☕

Hình dung bạn vào một quán cà phê đông khách:

1. Bạn **gọi món** ở quầy → thu ngân đưa cho bạn **số thứ tự** rồi nói "cứ ngồi đi, xong gọi".
2. Bạn **đi ngồi làm việc khác**, không phải đứng ì ở quầy chờ.
3. Phiếu order của bạn được **dán lên một hàng phiếu chờ**.
4. **Nhân viên pha chế** lấy phiếu xuống, pha từng ly.
5. Pha xong, họ **gọi số** của bạn / cập nhật **bảng điện tử** báo "đơn X đã xong".
6. Thỉnh thoảng bạn **liếc bảng số** xem tới lượt mình chưa.

Toàn bộ hệ thống async trong project **chính là mô hình này**. Ánh xạ:

| Trong quán cà phê | Thuật ngữ kỹ thuật | Trong project |
| --- | --- | --- |
| Bạn gọi món | Client gửi **request** | `POST /ingest/run` |
| Số thứ tự đưa ngay | **job_id** (trả về tức thì) | `{"job_id": "...", "status": "queued"}` |
| Bạn đi ngồi, không đứng chờ | **Bất đồng bộ (async)** | API trả lời ngay, không block |
| Một "việc cần làm" (pha 1 ly) | **Task / Tác vụ** | `ingest_file_subtask` |
| Hàng phiếu chờ | **Hàng đợi (Queue) / Broker** | [[Redis]] |
| Nhân viên pha chế | **Worker** | container `fpt-worker` |
| Bảng điện tử báo đơn xong | **Result backend / Job state** | hash `job:{id}` trong Redis |
| Bạn liếc bảng số | **Polling** | `GET /jobs/{id}` |

### Giải nghĩa từng khái niệm

> [!note] Đồng bộ (synchronous) vs Bất đồng bộ (asynchronous)
> - **Đồng bộ:** bạn đứng ở quầy chờ pha xong mới đi → làm xong việc A rồi mới làm việc B. Đơn giản nhưng **bị chặn (block)**: pha lâu thì bạn đứng chôn chân.
> - **Bất đồng bộ:** nhận số rồi đi làm việc khác, việc pha chế diễn ra "ở chỗ khác, lúc khác". Không bị chặn, nhưng phải có cơ chế **báo kết quả về sau**.
> Ingestion (parse → embed → upsert) rất lâu, nên **bắt buộc** phải async, nếu không HTTP request sẽ treo hàng phút.

> [!note] Task (tác vụ) là gì?
> Là **một đơn vị công việc** được đóng gói để chạy ở nơi khác. Trong Python với [[Celery]], task chỉ là một hàm được đánh dấu `@celery_app.task`. Khi ta "gửi task", thực chất ta gửi đi *tên hàm + tham số*, chứ không chạy hàm ngay tại chỗ.

> [!note] Hàng đợi (Queue) & Message Broker là gì?
> **Hàng đợi** = danh sách công việc xếp theo thứ tự "ai vào trước làm trước" (FIFO). **Message broker** là phần mềm trung gian giữ hàng đợi đó, đứng giữa **người gửi việc** (API) và **người làm việc** (worker) để hai bên không cần biết nhau, không cần online cùng lúc. Ở project này, [[Redis]] đóng vai broker — chính là "hàng phiếu chờ".

> [!note] Worker là gì?
> Là **tiến trình chạy nền** liên tục "canh" hàng đợi: có việc thì lấy ra làm, làm xong lấy việc tiếp theo. Có thể chạy **nhiều worker song song** như nhiều nhân viên pha chế → xử lý nhiều đơn cùng lúc. Trong project, worker là một **container Docker riêng** (`fpt-worker`), tách khỏi container API.

> [!note] Celery là gì?
> Là **thư viện Python** lo toàn bộ phần "khó" của mô hình trên: đóng gói task thành message, đẩy vào broker, để worker lấy ra chạy, thu kết quả về. Ta chỉ cần viết hàm và đánh dấu `@task`; Celery lo phần vận chuyển. #celery

> [!note] Redis là gì?
> Là một **kho dữ liệu trong bộ nhớ (in-memory)** cực nhanh, lưu dữ liệu dạng key–value. Nhanh nên rất hợp làm hàng đợi, bộ đếm, khoá, cache. Trong project, một mình Redis kiêm **4 việc**: hàng đợi (broker), lưu kết quả, lưu trạng thái job, và giữ khoá chống chạy trùng. #redis

Sau khi nắm 7 khái niệm trên, các mục dưới sẽ đi sâu từng phần và chỉ rõ **code ở đâu trong project**.

---

## 1. Tổng quan: Vì sao cần Async Job

Một lượt ingestion phải **parse → chunk → embed → upsert** cho hàng chục–trăm file. Riêng bước [[Embeddings|embedding]] gọi [[Ollama]] cho từng chunk có thể mất vài giây mỗi chunk. Nếu xử lý ngay trong HTTP request:

- Request bị **block** hàng phút → client timeout.
- Không thể theo dõi tiến độ, không retry được khi lỗi giữa chừng.
- Một file hỏng làm sập cả lượt.

> [!tip] Pattern bất đồng bộ
> **Nhận request → trả `job_id` ngay (`queued`) → xử lý ở tiến trình nền → client poll trạng thái** qua `GET /jobs/{id}`. Đây là ứng dụng trực tiếp của [[Message Queue]] + [[Worker Pool]].

Luồng end-to-end trong project:

```mermaid
flowchart LR
    A["Client"] -->|"POST /ingest/run"| B["FastAPI (Producer)"]
    B -->|"acquire folder lock"| R[("Redis")]
    B -->|"apply_async(ingest_task)"| R
    B -->|"job_id, status=queued"| A
    R -->|"deliver message"| W["Celery Worker"]
    W -->|"fan-out: 1 subtask / file"| S1["ingest_file_subtask"]
    W --> S2["ingest_file_subtask"]
    S1 -->|"embed"| O["Ollama"]
    S1 -->|"upsert"| Q["Qdrant"]
    S1 & S2 -->|"fan-in (chord callback)"| F["finalize_ingest_job"]
    F -->|"job status + counters"| R
    A -->|"GET /jobs/{id} (poll)"| B
```

---

## 2. Kiến trúc Celery

[[Celery]] là một **distributed task queue**: tách việc *gửi yêu cầu làm việc* khỏi *thực thi công việc*. Bốn thành phần:

| Thành phần | Vai trò | Trong project |
| --- | --- | --- |
| **Producer** | Đẩy task vào hàng đợi | [[FastAPI]] route `ingest_run()` |
| **Broker** | Hàng đợi message trung gian | [[Redis]] (`redis://redis:6379/0`) |
| **Worker** | Lấy message ra và thực thi | container `fpt-worker` |
| **Result Backend** | Lưu kết quả/ trạng thái task | [[Redis]] (dùng cho chord) |

> [!abstract] Khái niệm: Serialize / Deserialize
> **Serialize** = biến một đối tượng trong bộ nhớ (dict, list...) thành **chuỗi text/byte** để gửi đi qua mạng hoặc lưu xuống. **Deserialize** = quá trình ngược lại, dựng lại đối tượng từ chuỗi đó. Giống như gói hàng vào thùng để chuyển phát (serialize) rồi bên nhận mở thùng ra (deserialize). Project chọn định dạng **JSON** để đóng gói.

Một **task** là hàm Python được đánh dấu `@celery_app.task`. Khi producer gọi `.apply_async()` / `.send_task()`, Celery **serialize** tham số thành message JSON và đẩy vào broker; worker nhận, **deserialize** rồi chạy.

> [!example] Áp dụng — `src/app/core/celery_app.py`
> ```python
> celery_app = Celery(
>     "worker",
>     broker=broker_url,           # redis://redis:6379/0
>     backend=result_backend,      # redis://redis:6379/0
>     include=["app.tasks.ingest"],  # nơi Celery tìm định nghĩa task
> )
>
> celery_app.conf.update(
>     task_serializer="json",
>     result_serializer="json",
>     accept_content=["json"],   # chỉ chấp nhận JSON — an toàn hơn pickle
>     timezone="UTC",
>     enable_utc=True,
>     worker_prefetch_multiplier=1,
>     task_acks_late=True,
>     broker_transport_options={"visibility_timeout": 3600},
> )
> ```

> [!note] Vì sao JSON, không pickle
> `accept_content=["json"]` chặn deserialize pickle — tránh lỗ hổng thực thi mã tuỳ ý khi broker bị chèn message độc. Đánh đổi: tham số task phải là kiểu JSON-serializable (dict/list/str/số) → project luôn truyền `dict` thuần cho subtask.

#celery/architecture

---

## 3. Redis Broker & Result Backend

[[Redis]] trong hệ thống này đảm nhiệm **bốn vai trò cùng lúc** — một điểm thiết kế gọn gàng, chỉ cần một service hạ tầng:

1. **Message broker** — hàng đợi task của Celery.
2. **Result backend** — lưu kết quả subtask để [[Chord]] tổng hợp.
3. **Job state store** — hash `job:{id}` chứa trạng thái + counters (xem [[#7. State Machine & Job Store]]).
4. **Distributed lock** — khoá thư mục chống chạy trùng (xem [[Distributed Lock]]).

> [!example] Áp dụng — `docker-compose.yml`
> ```yaml
> redis:
>   image: redis:7-alpine
>   command: redis-server --appendonly yes   # bật AOF
>   healthcheck:
>     test: ["CMD", "redis-cli", "ping"]
>
> worker:
>   command: python -m celery -A app.core.celery_app worker --loglevel=info
>   environment:
>     CELERY_BROKER_URL: redis://redis:6379/0
>     CELERY_RESULT_BACKEND: redis://redis:6379/0
>   depends_on:
>     redis: { condition: service_healthy }
> ```

> [!tip] AOF = chống mất job khi sập
> `--appendonly yes` bật **Append-Only File**: mọi lệnh ghi được log xuống đĩa. Nếu Redis/worker restart, hàng đợi task và trạng thái job được phục hồi thay vì mất trắng → phục vụ đúng yêu cầu *"Service restart → recovery without corrupted job state"*.

> [!note] `visibility_timeout = 3600`
> Redis không có cơ chế *ack* gốc như RabbitMQ. Celery mô phỏng bằng **visibility timeout**: sau khi worker nhận message, nếu trong **3600s (1 giờ)** task chưa được ack (worker chết giữa chừng), message trở lại hàng đợi để giao lại. Giá trị này nên **lớn hơn thời gian chạy task lâu nhất** để tránh giao trùng nhầm.

#redis/broker #redis/aof

---

## 4. Task Queue Pattern: Fan-out / Fan-in ([[Chord]])

> [!abstract] Khái niệm: Fan-out, Fan-in, Callback
> - **Fan-out (toả ra):** chia một việc lớn thành nhiều việc nhỏ chạy **song song**. Ví dụ: 10 nhân viên pha 10 ly cùng lúc thay vì 1 người pha lần lượt.
> - **Fan-in (gom lại):** đợi **tất cả** việc nhỏ xong rồi **tổng hợp** kết quả. Ví dụ: khi cả 10 ly xong mới dọn ra khay chung và báo "đơn hoàn tất".
> - **Callback:** một hàm được gọi **tự động về sau**, khi một việc nào đó hoàn thành — không phải ta gọi tay. Ở đây là hàm tổng hợp chạy ngay sau khi mọi ly xong.
> **[[Chord]]** của Celery gói cả 3 ý này lại thành một.

Thay vì một task khổng lồ xử lý tuần tự mọi file, project dùng **[[Chord]]** — một primitive của Celery gộp:

> **chord = group(nhiều task song song) + một callback chạy sau khi TẤT CẢ xong**

- **Fan-out:** master task tách mỗi file thành một `ingest_file_subtask` độc lập → nhiều worker/process chạy **song song**.
- **Fan-in:** khi mọi subtask hoàn tất, Celery tự gọi **callback** `finalize_ingest_job` với *list kết quả* của toàn bộ subtask → tổng hợp counters và chốt trạng thái job.

> [!example] Áp dụng — `src/app/tasks/ingest.py`
> ```python
> subtasks = [
>     ingest_file_subtask.s({"source": f.source, "content": f.content}, job_id)
>     for f in files
> ]
> callback = finalize_ingest_job.s(job_id)   # nhận list kết quả làm arg đầu
> chord(subtasks)(callback)                  # fan-out rồi fan-in
> ```

### Idempotency — [[Deterministic ID]]

> [!abstract] Khái niệm: Idempotent (bất biến khi lặp)
> Một thao tác **idempotent** là thao tác **chạy 1 lần hay chạy 10 lần đều cho cùng một kết quả**, không nhân bản. Ví dụ: nút "lưu" ghi đè cùng một file (idempotent) khác với nút "thêm dòng" cứ bấm là sinh thêm (không idempotent). Ingest lại cùng một file **không được** tạo vector trùng → cần idempotent.

Mỗi chunk lên [[Qdrant]] có **Point ID sinh xác định** từ `source + chunk_index`, nên ingest lại cùng file sẽ **ghi đè** thay vì tạo vector trùng:

```python
def make_point_id(source, chunk_index):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{source}:{chunk_index}"))
```

Upsert được chia **batch 50 chunk** (`BATCH_SIZE = 50`) để tránh *broken pipe* với file lớn.

### Missing Result Detection

Callback **dedupe** kết quả theo tên file rồi so với `docs_total`:

```python
deduped = {r["file"]: r for r in results if "file" in r}
if len(deduped) < docs_total:
    # thiếu kết quả → worker crash giữa chừng → báo FAILED thay vì thành công ảo
```

> [!tip] Vì sao subtask không bao giờ raise
> `ingest_file_subtask` bọc toàn bộ trong `try/except` và **luôn return dict** (`ok` / `skipped` / `failed`). Nhờ vậy một file lỗi **không phá vỡ chord** — callback vẫn nhận đủ kết quả và một file hỏng không làm sập cả batch.

#celery/chord #idempotency

---

## 5. Worker Lifecycle

> [!abstract] Khái niệm: Process, Pool, "prefork"
> - **Process (tiến trình):** một bản chạy độc lập của chương trình, có bộ nhớ riêng.
> - **Pool (bể):** một nhóm process được tạo sẵn để chia nhau việc.
> - **Prefork:** process "cha" **sinh sẵn** (fork) nhiều process "con" từ trước; mỗi con là một worker thực thụ nhận task. Nhờ tạo sẵn nên không tốn thời gian khởi tạo lại cho từng việc.
> - **Vòng đời (lifecycle):** các mốc "sinh ra → làm việc → kết thúc" của một process, cho phép ta gắn hành động vào lúc **vừa khởi động** (ví dụ: mở sẵn kết nối).

Celery worker mặc định dùng **prefork pool**: master process fork ra nhiều child process, mỗi child xử lý task tuần tự. Vòng đời quan trọng với các tài nguyên **đắt để khởi tạo** (kết nối DB, model client).

> [!example] Áp dụng — singleton per-process, `src/app/core/celery_app.py`
> ```python
> worker_qdrant_client = None
> worker_embedder = None
>
> @worker_process_init.connect
> def init_worker(**kwargs):
>     global worker_qdrant_client, worker_embedder
>     worker_qdrant_client = QdrantClient()
>     worker_embedder = OllamaEmbedder()
> ```
> Signal `worker_process_init` chạy **một lần khi mỗi child process khởi động** → mỗi worker giữ **một** `QdrantClient` + `OllamaEmbedder` dùng lại cho mọi task, tránh tạo mới ở từng lần chạy.

> [!note] `worker_prefetch_multiplier = 1`
> Mặc định worker "prefetch" nhiều message một lúc để tăng throughput. Với task **nặng và lâu** (embedding), đặt `= 1` để worker chỉ giữ đúng 1 task đang xử lý → phân phối đều, không để một worker ôm hàng loạt task trong khi worker khác rảnh.

> [!abstract] Khái niệm: Ack & At-least-once
> - **Ack (acknowledge — xác nhận):** worker báo cho broker "tôi đã làm xong message này, xoá khỏi hàng đợi đi".
> - **At-least-once (ít nhất một lần):** cam kết mỗi việc **được thực thi tối thiểu một lần**, kể cả khi có sự cố (có thể lặp lại, nên cần [[Idempotency|idempotent]] để lặp không hại). Ngược với *at-most-once* (có thể mất việc) — ở đây ta chọn thà làm lại còn hơn mất.

> [!tip] Chống mất việc khi worker chết
> Cả hai task đặt `acks_late=True` + `reject_on_worker_lost=True`. Message chỉ được **ack sau khi task chạy xong** (không phải lúc nhận). Nếu worker chết giữa chừng, message chưa ack → hết `visibility_timeout` sẽ được **giao lại** cho worker khác → đảm bảo **at-least-once**.

Lệnh khởi động worker (container `fpt-worker`):

```text
python -m celery -A app.core.celery_app worker --loglevel=info
```

#worker/lifecycle #celery/prefork

---

## 6. Retry Policy — hai tầng

Hệ thống có **hai lớp phục hồi** bổ trợ nhau:

### Tầng 1 — Redelivery ở broker (tự động)

Nhờ `acks_late` + `reject_on_worker_lost` + `visibility_timeout=3600`: khi **worker chết** giữa lúc chạy, message quay lại hàng đợi và được **giao lại** tự động. Đây là phục hồi *hạ tầng*, không phải retry đếm số lần.

### Tầng 2 — Retry ở tầng ứng dụng (chủ động)

Project chọn mô hình retry **app-level**: mỗi lần retry tạo **một job mới** truy vết về job cũ, cho phép giữ lịch sử và theo dõi độc lập.

> [!example] Áp dụng — `POST /jobs/{job_id}/retry` (`src/app/api/routes/jobs.py`)
> ```python
> # Chỉ job đã FAILED mới được retry (đang chạy → 409, trạng thái khác → 400)
> new_job_id = f"retry-{uuid.uuid4().hex[:8]}-{job_id}"
> job_store.create_job(new_job_id, retry_of=job_id)   # con trỏ retry_of
> celery_app.send_task(
>     "app.tasks.ingest.ingest_task",
>     kwargs={"job_id": new_job_id, "folder_path": settings.ingest_folder},
> )
> ```

| Khía cạnh | Cách làm trong project |
| --- | --- |
| Điều kiện retry | Chỉ job `failed` (running/queued → `409`, khác → `400`) |
| Định danh | `retry-<hex8>-<oldid>`, kèm trường `retry_of` |
| Cách dispatch | `send_task(...)` một `ingest_task` mới |
| Cô lập lỗi file | Subtask trả `failed` trong list, không raise |

> [!note] Lựa chọn thiết kế
> Project dùng retry **app-level** (tạo job mới) thay cho `autoretry_for`/`max_retries` của Celery, để mỗi lần thử là một bản ghi job độc lập — dễ audit và hiển thị trên API `GET /jobs`. Redelivery của Celery lo phần *worker chết*; retry app-level lo phần *người vận hành chủ động chạy lại*.

#retry #celery/redelivery

---

## 7. State Machine & Job Store

> [!abstract] Khái niệm: State machine, Race condition, Atomic, Lua, TTL
> - **State machine (máy trạng thái):** mô tả job chỉ được ở **một số trạng thái xác định** và chỉ được đi theo **những đường chuyển hợp lệ**. Ví dụ: một job đã `succeeded` thì không thể quay lại `running`.
> - **Race condition (tương tranh):** khi **hai tiến trình cùng đọc–sửa–ghi** một dữ liệu gần như cùng lúc, dẫn tới kết quả sai. Ví dụ: hai worker cùng thấy job `queued` rồi cùng chuyển sang `running`.
> - **Atomic (nguyên tử):** một thao tác **hoặc chạy trọn vẹn, hoặc không chạy gì**, không ai chen được vào giữa → chống race condition.
> - **Lua script:** đoạn mã Redis chạy **nguyên khối** ở phía server; nhờ vậy "kiểm tra trạng thái rồi ghi trạng thái mới" thành **một** thao tác atomic.
> - **TTL (Time To Live):** thời gian sống của một key trong Redis; hết hạn key **tự xoá** → dọn rác tự động.
> - **Distributed lock (khoá phân tán):** một "chìa khoá" chung trên Redis để đảm bảo **chỉ một** tiến trình được làm một việc tại một thời điểm (xem [[Distributed Lock]]).

Trạng thái job là **máy trạng thái một chiều** (one-way transition) — đã vào trạng thái cuối thì không quay lại:

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> running
    queued --> failed
    running --> succeeded
    running --> failed
    succeeded --> [*]
    failed --> [*]
```

> [!example] Áp dụng — `src/app/core/job_store.py`
> - Mỗi job là **Redis hash** `job:{id}` gồm: `status`, `created_at`, `started_at`, `finished_at`, `duration_seconds`, `docs_total/processed/failed/skipped`, `error_message`, `retry_of`.
> - Chuyển trạng thái được thực thi **atomic bằng Lua script** (`LUA_STATE_TRANSITION`) — kiểm tra transition hợp lệ *và* ghi timestamp trong **một** thao tác không thể chen ngang, chống race condition khi nhiều tiến trình cùng cập nhật.
> - Mỗi lần chuyển trạng thái **reset TTL = 86400s (24h)**.

### [[Distributed Lock]] — chống double-dispatch

> [!tip] Folder Lock
> Trước khi nhận một lượt ingest, `POST /ingest/run` acquire khoá trên thư mục:
> ```python
> # SET NX EX 21600 (6 giờ), key = ingest:lock:{sha256(normpath(folder))}
> if not job_store.acquire_folder_lock(folder, job_id):
>     raise HTTPException(409, "A job is already running for this folder.")
> ```
> Gọi `/ingest/run` lần hai khi đang chạy → nhận **409 Conflict**. Giải phóng khoá dùng **compare-and-delete Lua** (`LUA_RELEASE_LOCK`): chỉ đúng job sở hữu khoá mới xoá được, tránh xoá nhầm khoá của job khác.

#state-machine #distributed-lock #redis/lua

---

## 8. Bảng ánh xạ Lý thuyết → Code

| Khái niệm | File | Chi tiết |
| --- | --- | --- |
| Celery app + serialization | `src/app/core/celery_app.py` | `Celery(...)`, `task_serializer="json"`, `accept_content=["json"]` |
| Broker / Result backend | `docker-compose.yml`, env | `CELERY_BROKER_URL`, `CELERY_RESULT_BACKEND` = `redis://redis:6379/0` |
| Redis AOF durability | `docker-compose.yml` | `redis:7-alpine`, `redis-server --appendonly yes` |
| Fan-out/Fan-in | `src/app/tasks/ingest.py` | `chord(subtasks)(callback)` |
| Idempotent upsert | `src/app/clients/qdrant_client.py` | `make_point_id = uuid5(NAMESPACE_URL, "source:index")` |
| Missing result detection | `src/app/tasks/ingest.py` | dedupe theo `r["file"]` vs `docs_total` |
| Worker singleton | `src/app/core/celery_app.py` | `@worker_process_init.connect → init_worker` |
| Fair dispatch | `src/app/core/celery_app.py` | `worker_prefetch_multiplier=1` |
| At-least-once | `src/app/tasks/ingest.py` | `acks_late=True`, `reject_on_worker_lost=True` |
| Redelivery window | `src/app/core/celery_app.py` | `broker_transport_options={"visibility_timeout": 3600}` |
| Retry app-level | `src/app/api/routes/jobs.py` | `retry-<hex8>-<oldid>`, `send_task(...)` |
| State machine atomic | `src/app/core/job_store.py` | `LUA_STATE_TRANSITION`, TTL 86400 |
| Distributed lock | `src/app/core/job_store.py` | `SET NX EX 21600`, `LUA_RELEASE_LOCK` |

---

## 9. Tổng kết

> [!summary] Điểm mạnh kiến trúc async của project
> - **Bất đồng bộ thật:** API trả `job_id` tức thì, việc nặng chạy nền trên [[Celery]] worker.
> - **Song song hoá:** [[Chord]] fan-out mỗi file thành một subtask độc lập, cô lập lỗi.
> - **At-least-once:** `acks_late` + `reject_on_worker_lost` + `visibility_timeout` + Redis AOF → không mất job khi worker/service restart.
> - **Idempotent:** Deterministic Point ID → ingest lại không sinh vector trùng.
> - **An toàn tương tranh:** Lua state machine + Folder Lock chống double-dispatch và race condition.

---

## Liên kết / Xem thêm

- [[Chunking]] — bước chia nhỏ văn bản trước khi embed
- [[Qdrant]] — nơi lưu vector, đích của upsert
- [[Ollama]] — sinh embedding trong subtask
- [[RAG]] — bức tranh tổng thể pipeline
- [[FastAPI]] — producer đẩy task
- [[Docker Compose]] — orchestrate redis + worker + api
- [[Distributed Lock]] · [[Message Queue]] · [[Idempotency]] — khái niệm nền
