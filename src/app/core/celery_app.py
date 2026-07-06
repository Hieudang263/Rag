import os

from celery import Celery

# Use the CELERY_BROKER_URL from environment or default to the redis service
broker_url = os.environ.get("CELERY_BROKER_URL", "redis://redis:6379/0")
result_backend = os.environ.get("CELERY_RESULT_BACKEND", "redis://redis:6379/0")

celery_app = Celery(
    "worker",
    broker=broker_url,
    backend=result_backend,
    include=[
        "app.services.tasks"
    ],  # You can add the modules containing your tasks here
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
)
