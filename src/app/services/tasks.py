from celery import chord
from celery.signals import task_postrun, task_prerun

from app.clients.qdrant_client import QdrantPoint, make_point_id
from app.core.celery_app import celery_app
from app.core.config import settings
from app.core.job_store import job_store
from app.services.chunking_service import Chunker
from app.services.reader_service import FolderReader


@task_prerun.connect
def on_task_start(task_id, task, *args, **kwargs):
    # Retrieve job_id from kwargs if it's the master task
    job_id = kwargs.get("kwargs", {}).get("job_id")
    if job_id and task.name == "app.services.tasks.ingest_master_task":
        job_store.update_job_status(job_id, "running")


@task_postrun.connect
def on_task_done(task_id, task, state, *args, **kwargs):
    job_id = kwargs.get("kwargs", {}).get("job_id")
    if job_id and task.name == "app.services.tasks.ingest_master_task":
        job_store.update_job_status(
            job_id, "succeeded" if state == "SUCCESS" else "failed"
        )


@celery_app.task(bind=True, acks_late=True, reject_on_worker_lost=True)
def ingest_file_subtask(self, file_dict: dict, job_id: str):
    """
    Xử lý duy nhất 1 file: chunk -> embed -> upsert
    """
    from app.core.celery_app import worker_embedder, worker_qdrant_client

    source = file_dict["source"]
    content = file_dict["content"]

    try:
        chunker = Chunker(
            chunk_size=settings.chunk_size,
            chunk_overlap=settings.chunk_overlap,
            strategy=settings.chunk_strategy,
        )
        split_result = chunker.split(content, source=source)

        points = []
        for chunk in split_result.chunks:
            # TODO: Có thể tối ưu batch embedding ở mức file (truyền mảng nhiều chunk)
            vector = worker_embedder.embed(chunk.text)
            points.append(
                QdrantPoint(
                    id=make_point_id(source, chunk.index),
                    vector=vector,
                    payload={
                        "source": source,
                        "chunk_index": chunk.index,
                        "text": chunk.text,
                        "char_start": chunk.char_start,
                        "char_end": chunk.char_end,
                    },
                )
            )

        worker_qdrant_client.upsert(points)

        # Cập nhật metric vào Job Store
        job_store.increment_metric(job_id, "files_processed", 1)
        job_store.increment_metric(job_id, "total_chunks_upserted", len(points))
        return {"source": source, "chunks": len(points), "status": "success"}

    except Exception as exc:
        error_detail = {"source": source, "error": str(exc)}
        job_store.append_error(job_id, error_detail)
        raise exc  # Throw lỗi để Celery retry hoặc ghi nhận failed


@celery_app.task(bind=True, acks_late=True, reject_on_worker_lost=True)
def ingest_master_task(self, job_id: str):
    """
    Task cha:
    1. Đọc danh sách file từ thư mục.
    2. Gọi ensure_collection đúng 1 lần.
    3. Sinh các subtasks và dùng chord để đợi hoàn thành.
    """
    from app.core.celery_app import worker_qdrant_client

    # Chạy khởi tạo collection 1 lần an toàn
    worker_qdrant_client.ensure_collection()

    reader = FolderReader(settings.ingest_folder)
    files = reader.read_all()

    if not files:
        job_store.update_job_status(job_id, "succeeded")
        return {"job_id": job_id, "files_found": 0, "status": "empty"}

    job_store.increment_metric(job_id, "files_found", len(files))

    # Đẩy từng file vào một subtask riêng (Fan-out)
    subtasks = []
    for doc_file in files:
        # Chuyển đổi pydantic model sang dict để celery truyền được
        file_dict = {"source": doc_file.source, "content": doc_file.content}
        subtasks.append(ingest_file_subtask.s(file_dict, job_id))

    # Sử dụng chord để theo dõi khi toàn bộ subtasks chạy xong
    # chord(header)(callback)
    callback = finalize_ingest_job.si(job_id)
    chord(subtasks)(callback)

    return {"job_id": job_id, "files_found": len(files), "status": "fan_out_started"}


@celery_app.task
def finalize_ingest_job(job_id: str):
    # Callback khi tất cả subtask chạy xong
    job_store.update_job_status(job_id, "succeeded")
    return {"job_id": job_id, "status": "completed"}
