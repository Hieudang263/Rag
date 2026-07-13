import os

from celery import Celery
from celery.signals import worker_process_init

# Use the CELERY_BROKER_URL from environment or default to the redis service
broker_url = os.environ.get("CELERY_BROKER_URL", "redis://redis:6379/0")
result_backend = os.environ.get("CELERY_RESULT_BACKEND", "redis://redis:6379/0")

celery_app = Celery(
    "worker",
    broker=broker_url,
    backend=result_backend,
    include=["app.tasks.ingest"],  # You can add the modules containing your tasks here
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    worker_prefetch_multiplier=1,
    task_acks_late=True,
    broker_transport_options={"visibility_timeout": 3600},
    worker_send_task_events=True,
    task_send_sent_event=True,
    task_track_started=True,  # Gợi ý nâng cấp: Giúp Flower hiện rõ trạng thái STARTED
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
