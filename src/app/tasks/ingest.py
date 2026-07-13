import logging

from celery import chord

from app.clients.qdrant_client import QdrantPoint, make_point_id
from app.core.celery_app import celery_app
from app.core.config import settings
from app.core.job_store import job_store
from app.services.chunking_service import Chunker
from app.services.reader_service import FolderReader

logger = logging.getLogger(__name__)


@celery_app.task(bind=True, acks_late=True, reject_on_worker_lost=True)
def ingest_file_subtask(self, file_dict: dict, job_id: str):
    """
    Subtask xử lý từng file. LUÔN LUÔN return, KHÔNG raise exception.
    """
    from app.core.celery_app import worker_embedder, worker_qdrant_client

    source = file_dict["source"]
    content = file_dict["content"]

    try:
        import hashlib

        file_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()

        # Check existing
        existing_payload = worker_qdrant_client.search_by_source(source)
        status_to_return = "ok"

        logger.info(f"existing_payload for {source}: {existing_payload}")

        if existing_payload:
            existing_hash = existing_payload.get("file_hash")
            logger.info(f"existing_hash: {existing_hash}, file_hash: {file_hash}")
            if existing_hash == file_hash:
                return {"file": source, "status": "skipped", "reason": "hash_matched"}
            else:
                # Need to update: delete old vectors first
                logger.info(f"Hash changed for {source}, deleting old points...")
                worker_qdrant_client.delete_by_source(source)
                status_to_return = "updated"

        chunker = Chunker(
            chunk_size=settings.chunk_size,
            chunk_overlap=settings.chunk_overlap,
            strategy=settings.chunk_strategy,
        )
        split_result = chunker.split(content, source=source)

        # Nếu file rỗng (không chia được chunk nào)
        if not split_result.chunks:
            return {"file": source, "status": "skipped", "reason": "empty content"}

        points = []
        for chunk in split_result.chunks:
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
                        "file_hash": file_hash,
                    },
                )
            )

        # Upsert theo batch nhỏ 50 chunk để tránh lỗi Broken pipe với file lớn
        BATCH_SIZE = 50
        for i in range(0, len(points), BATCH_SIZE):
            batch = points[i : i + BATCH_SIZE]
            worker_qdrant_client.upsert(batch)
            logger.info(
                "Upserted batch %d (%d chunks) for %s",
                i // BATCH_SIZE + 1,
                len(batch),
                source,
            )

        return {"file": source, "status": status_to_return, "chunks": len(points)}

    except Exception as exc:
        logger.error(f"Error processing {source}: {exc}")
        return {"file": source, "status": "failed", "error": str(exc)}


@celery_app.task(bind=True, acks_late=True, reject_on_worker_lost=True)
def ingest_task(self, job_id: str, folder_path: str):
    """
    Task cha entrypoint (Master Task)
    """
    from app.core.celery_app import worker_qdrant_client

    # Update state via state machine
    if not job_store.update_job_status(job_id, "running"):
        logger.warning(f"Job {job_id} expired or invalid state transition. Aborting.")
        return {"job_id": job_id, "status": "aborted"}

    try:
        worker_qdrant_client.ensure_collection()

        reader = FolderReader(folder_path)
        files = reader.read_all()

        job_store.set_docs_total(job_id, len(files))

        if not files:
            # Finish immediately
            job_store.finalize_job(
                job_id, "succeeded", docs_processed=0, docs_failed=0, docs_skipped=0
            )
            job_store.release_folder_lock(settings.ingest_folder, job_id)
            return {"job_id": job_id, "files_found": 0, "status": "empty_success"}

        subtasks = []
        for doc_file in files:
            file_dict = {"source": doc_file.source, "content": doc_file.content}
            subtasks.append(ingest_file_subtask.s(file_dict, job_id))

        # chord pass list of results into the first arg of finalize_ingest_job
        callback = finalize_ingest_job.s(job_id)
        chord(subtasks)(callback)

        return {
            "job_id": job_id,
            "files_found": len(files),
            "status": "fan_out_started",
        }

    except Exception as exc:
        logger.error(f"Master task error for job {job_id}: {exc}")
        job_store.update_job_status(job_id, "failed", error_message=str(exc))
        job_store.release_folder_lock(settings.ingest_folder, job_id)
        raise exc


@celery_app.task
def finalize_ingest_job(results: list, job_id: str):
    """
    Callback tổng hợp kết quả khi toàn bộ file đã xong.
    Ngăn chặn double-count tuyệt đối.
    """
    # Khử trùng lặp Last-write-wins
    deduped_results = {
        r["file"]: r for r in results if isinstance(r, dict) and "file" in r
    }

    job_info = job_store.get_job(job_id)
    docs_total = job_info.get("docs_total", 0) if job_info else 0

    if len(deduped_results) < docs_total:
        missing_count = docs_total - len(deduped_results)
        error_message = (
            f"Missing results for {missing_count} files (possible chord desync)"
        )
        job_store.finalize_job(
            job_id=job_id,
            status="failed",
            docs_processed=0,
            docs_failed=missing_count,
            docs_skipped=0,
            error_message=error_message,
        )
        job_store.release_folder_lock(settings.ingest_folder, job_id)
        return {
            "job_id": job_id,
            "status": "failed",
            "error": error_message,
        }

    processed = 0
    failed = 0
    skipped = 0
    updated = 0
    error_details = []

    for r in deduped_results.values():
        status = r.get("status")
        if status == "ok":
            processed += 1
        elif status == "failed":
            failed += 1
            error_details.append({"file": r.get("file"), "error": r.get("error")})
        elif status == "skipped":
            skipped += 1
        elif status == "updated":
            updated += 1

    final_status = "succeeded" if failed == 0 else "failed"

    # Store errors back to job store string
    import json

    error_message = json.dumps(error_details) if error_details else ""

    job_store.finalize_job(
        job_id=job_id,
        status=final_status,
        docs_processed=processed,
        docs_failed=failed,
        docs_skipped=skipped,
        docs_updated=updated,
        error_message=error_message,
    )

    job_store.release_folder_lock(settings.ingest_folder, job_id)

    return {
        "job_id": job_id,
        "status": final_status,
        "processed": processed,
        "failed": failed,
        "skipped": skipped,
        "updated": updated,
    }
