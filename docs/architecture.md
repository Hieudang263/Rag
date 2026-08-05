# Kiến trúc — Document Ingestion Pipeline

> Sơ đồ đối chiếu theo đồ thị import thật của `src/app`. Render bằng bất kỳ trình xem Markdown hỗ trợ Mermaid (GitLab, VS Code + extension Mermaid, GitHub).

```mermaid
flowchart LR
    %% ================= ENTRYPOINT =================
    subgraph EP["Entrypoint"]
        main["main.py"] --> mw["middleware/request_id"]
        main --> router["api/router"]
    end

    %% ================= API ROUTES =================
    subgraph API["api/ — routes"]
        router --> r_ingest["ingest"]
        router --> r_jobs["jobs"]
        router --> r_search["search"]
        router --> r_health["health"]
    end

    %% ================= CONTROLLERS =================
    subgraph CTRL["controllers/"]
        c_ingest["ingest_controller"]
        c_search["search_controller"]
        c_health["health_controller"]
    end

    %% ================= ASYNC =================
    subgraph ASYNC["Async (Celery)"]
        celery["celery_app"] --> t_ingest["tasks/ingest"]
    end

    %% ================= SERVICES / CLIENTS =================
    subgraph SVC["services/ + clients/"]
        pipeline["ingest_pipeline"]
        reader["reader_service"]
        parser["parser_service"]
        ocr["ocr_service"]
        identity["identity_service"]
        chunking["chunking_service"]
        embed["embedding_service"]
        qclient["qdrant_client"]
        jobstore["job_store"]
    end

    %% ================= EXTERNAL =================
    subgraph EXT["External (Docker)"]
        redis[("Redis")]
        qdrant[("Qdrant")]
        ollama["Ollama"]
    end

    %% ---- routes -> controllers / async / jobstore ----
    r_ingest --> c_ingest
    r_search --> c_search
    r_health --> c_health
    r_ingest -->|enqueue| t_ingest
    r_ingest -->|create_job / lock| jobstore
    r_jobs -->|retry| celery
    r_jobs -->|get / list| jobstore

    %% ---- async worker ----
    celery -.->|singleton lúc boot| qclient
    celery -.->|singleton lúc boot| embed
    t_ingest -->|update / finalize| jobstore
    t_ingest -->|read_all| reader
    t_ingest --> pipeline

    %% ---- ingest_controller (dry-run đồng bộ) ----
    c_ingest -->|dry_run| pipeline
    c_ingest --> reader
    c_ingest --> chunking
    c_ingest --> embed
    c_ingest --> qclient

    %% ---- search ----
    c_search --> embed
    c_search --> qclient
    c_health -.-> qdrant
    c_health -.-> ollama

    %% ---- dây chuyền đọc file ----
    reader --> identity
    reader --> parser
    parser --> ocr

    %% ---- pipeline (hàm thuần) ----
    pipeline --> chunking
    pipeline --> qclient
    pipeline -.->|embed inject qua tham số| embed

    %% ---- ra hạ tầng ngoài ----
    jobstore -->|HSET + TTL 24h| redis
    celery -->|broker + backend| redis
    qclient -->|HTTP :6333| qdrant
    embed -->|HTTP :11434| ollama
```

## Đọc nhanh theo tầng

| Tầng | Vai trò | Thành phần chính |
|---|---|---|
| **Entrypoint** | Khởi động app, gắn `X-Request-ID` cho mọi request | `main.py`, `middleware/request_id` |
| **api/routes** | Tổng đài phân luồng HTTP, không xử lý nghiệp vụ | `ingest`, `jobs`, `search`, `health` |
| **controllers** | Logic nghiệp vụ, tách khỏi tầng HTTP | `ingest_controller`, `search_controller`, `health_controller` |
| **Async (Celery)** | Xử lý nạp tài liệu ở chế độ nền (fan-out per-file bằng Chord) | `celery_app`, `tasks/ingest` |
| **services + clients** | Dây chuyền đọc→bóc chữ→cắt→vector→lưu + trạng thái job | `reader/parser/ocr/identity/chunking/embedding`, `ingest_pipeline`, `qdrant_client`, `job_store` |
| **External (Docker)** | Hạ tầng nền tảng, chạy nội bộ | Redis, Qdrant, Ollama |

## Hai điểm thiết kế cần nhớ

- **`ingest_pipeline` là hàm thuần** — nó KHÔNG tự đọc file. Nội dung + identity được caller (`tasks/ingest` hoặc `ingest_controller`) đọc sẵn rồi truyền vào. Nhờ vậy test được độc lập, không cần I/O.
- **Nét đứt (`-.->`)** = dùng lúc chạy qua inject / HTTP / import trễ; **nét liền** = phụ thuộc import trực tiếp.

> `config` và `schemas/` được dùng xuyên suốt mọi tầng — không vẽ để đỡ rối.
> Không nằm trong luồng runtime (nên không vẽ): `services/job_manager.py` (chỉ tests dùng), `services/tasks.py` (không ai import).
