# Kiến trúc — Document Ingestion Pipeline

> Sơ đồ đối chiếu theo đồ thị import thật của `src/app` sau khi **loại bỏ hoàn toàn Celery** và chuyển sang kiến trúc **Streaming Kafka-Native**. Render bằng bất kỳ trình xem Markdown hỗ trợ Mermaid (GitLab, VS Code + extension Mermaid, GitHub).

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
        router --> r_webhooks["webhooks"]
    end

    %% ================= WORKERS (Asyncio) =================
    subgraph WORKERS["Workers (Kafka-Native)"]
        w_ingest["ingest_worker"]
        w_watch["file_watcher"]
        w_sched["scheduler"]
    end

    %% ================= SERVICES / CLIENTS =================
    subgraph SVC["services/ + clients/"]
        dispatch["ingestion_dispatch"]
        pipeline["ingest_pipeline"]
        reader["reader_service"]
        parser["parser_service"]
        ocr["ocr_service"]
        chunking["chunking_service"]
        embed["embedding_service"]
        qclient["qdrant_client"]
        jobstore["job_store"]
        gdrive["gdrive_change_detector"]
        kprod["kafka_producer_client"]
    end

    %% ================= EXTERNAL =================
    subgraph EXT["External (Docker)"]
        redis[("Redis")]
        kafka[(Kafka)]
        qdrant[("Qdrant")]
        ollama["Ollama (GPU)"]
    end

    %% ---- API / Dispatch -> Kafka ----
    r_ingest --> dispatch
    r_jobs -->|retry| dispatch
    dispatch -->|create_job| jobstore
    dispatch -->|emit event| kprod
    
    r_webhooks --> gdrive
    w_sched -->|lsjson-diff| gdrive
    gdrive -->|emit event| kprod
    w_watch -->|inotify event| kprod
    
    kprod -->|Topic: document-file-events| kafka

    %% ---- Worker -> Pipeline ----
    kafka -->|Consume (song song N file)| w_ingest
    w_ingest -->|increment counter| jobstore
    w_ingest -->|copyto temp| reader
    w_ingest --> pipeline

    %% ---- Dây chuyền đọc file ----
    reader --> parser
    parser --> ocr

    %% ---- Pipeline (Lõi xử lý) ----
    pipeline --> chunking
    pipeline --> qclient
    pipeline -.->|batch embed| embed

    %% ---- Hạ tầng ngoài ----
    jobstore -->|HSET| redis
    gdrive -->|State| redis
    qclient -->|HTTP| qdrant
    embed -->|HTTP| ollama
```

## Đọc nhanh theo tầng

| Tầng | Vai trò | Thành phần chính |
|---|---|---|
| **Entrypoint** | Khởi động app FastAPI, gắn `X-Request-ID` cho mọi request | `main.py`, `middleware/request_id` |
| **api/routes** | Tổng đài phân luồng HTTP, không xử lý nghiệp vụ | `ingest`, `jobs`, `search`, `health`, `webhooks` |
| **Workers (Asyncio)** | Tiến trình chạy ngầm. **(Thay thế Celery)** | `ingest_worker` (Xử lý file song song từ Kafka), `file_watcher` (inotify folder local), `scheduler` (Poll GDrive/S3), `webhook_receiver` (Tunnel ASGI app) |
| **services + clients** | Logic nòng cốt (bóc chữ, vector hoá, state, db client) | `ingestion_dispatch`, `ingest_pipeline`, `gdrive_change_detector`, parser/chunking/embedding/qdrant/jobstore/kafka clients |
| **External (Docker)** | Hạ tầng nền tảng chạy nội bộ | Kafka, Redis, Qdrant, Ollama |

## Kiến trúc Streaming (Hai điểm nhấn quan trọng)

- **Kafka-Native Per-File:** Mỗi tệp tin (từ GDrive, Inotify, Webhook, REST) được chuẩn hóa thành 1 `FileIngestEvent` và đưa vào Kafka. Tiến trình `ingest_worker` tiêu thụ các event này, xử lý song song (song song ở mức GPU / asyncio semaphore), giúp ngăn ngừa lỗi tràn RAM (OOM) kể cả khi thư mục có hàng vạn file.
- **`ingestion_dispatch` là cửa ngõ duy nhất:** Các route khởi tạo (`POST /ingest/run` hoặc `POST /jobs/{id}/retry`) không tự nạp file, chúng chỉ tạo Job trên Redis và phát các sự kiện file vào Kafka để `ingest_worker` làm việc.

> `config` và `schemas/streaming` được dùng xuyên suốt mọi tầng — không vẽ để đỡ rối.
> Nét đứt (`-.->`) = dùng lúc chạy qua inject / HTTP / import trễ; Nét liền = phụ thuộc import trực tiếp.
