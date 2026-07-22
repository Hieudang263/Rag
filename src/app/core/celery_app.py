import contextvars
import inspect
import logging
import os

from celery import Celery
from celery.signals import (
    task_postrun,
    task_prerun,
    worker_process_init,
)

job_id_var = contextvars.ContextVar("job_id", default="-")

old_factory = logging.getLogRecordFactory()


def record_factory(*args, **kwargs):
    record = old_factory(*args, **kwargs)
    record.job_id = getattr(record, "job_id", job_id_var.get())
    return record


logging.setLogRecordFactory(record_factory)


@task_prerun.connect
def task_prerun_handler(task_id, task, args, kwargs, **kw):
    job_id = "-"
    if "job_id" in kwargs:
        job_id = kwargs["job_id"]
    else:
        try:
            sig = inspect.signature(task.run)
            params = list(sig.parameters.values())
            # Tránh lệch tham số: nếu task có bind=True, tham số đầu tiên là self/task
            # nhưng Celery signal args lại không bao gồm self.
            if getattr(task, "bind", False) and params:
                params = params[1:]
            new_sig = sig.replace(parameters=params)
            bound_args = new_sig.bind(*args, **kwargs)
            bound_args.apply_defaults()
            job_id = bound_args.arguments.get("job_id", "-")
        except Exception:
            pass
    job_id_var.set(job_id)


@task_postrun.connect
def task_postrun_handler(task_id, task, *args, **kwargs):
    # Dọn dẹp context để chống rò rỉ (leak) sang task tiếp theo
    job_id_var.set("-")


# Use the CELERY_BROKER_URL from environment or default to the redis service
broker_url = os.environ.get("CELERY_BROKER_URL", "redis://redis:6379/0")
result_backend = os.environ.get("CELERY_RESULT_BACKEND", "redis://redis:6379/0")

celery_app = Celery(
    "worker",
    broker=broker_url,
    backend=result_backend,
    # Các module chứa task (ingest + đánh giá RAG Triad định kỳ)
    include=["app.tasks.ingest", "app.tasks.evaluation"],
)

# Lịch chạy ngầm cho RAG Triad Evaluation (Celery beat).
_eval_interval = float(os.environ.get("EVAL_INTERVAL_SECONDS", "900"))
celery_app.conf.beat_schedule = {
    "rag-triad-eval": {
        "task": "app.tasks.evaluation.run_rag_triad_eval",
        "schedule": _eval_interval,
    }
}

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="Asia/Ho_Chi_Minh",
    enable_utc=False,
    worker_prefetch_multiplier=1,
    task_acks_late=True,
    broker_transport_options={"visibility_timeout": 3600},
    worker_send_task_events=True,
    task_send_sent_event=True,
    task_track_started=True,
    worker_task_log_format=(
        "[job_id: %(job_id)s] [%(asctime)s: %(levelname)s/%(processName)s] "
        "%(task_name)s[%(task_id)s]: %(message)s"
    ),
    worker_log_format=(
        "[job_id: %(job_id)s] [%(asctime)s: %(levelname)s/%(processName)s] "
        "%(message)s"
    ),
)

# Global variables for singletons per worker process
worker_qdrant_client = None
worker_embedder = None


@worker_process_init.connect
def init_worker(**kwargs):
    global worker_qdrant_client, worker_embedder
    # Deferred import to avoid loading everything immediately
    from app.clients.qdrant_client import QdrantClient
    from app.services.embedding_service import OllamaEmbedder

    worker_qdrant_client = QdrantClient()
    worker_embedder = OllamaEmbedder()
