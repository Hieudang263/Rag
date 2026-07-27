from app.clients.qdrant_client import QdrantClient
from app.core.job_store import job_store
from app.core.metrics_state import metrics_state


def get_basic_metrics() -> dict[str, object]:
    try:
        jobs = job_store.list_jobs()
        last_job_status = jobs[0]["status"] if jobs else "no_jobs_yet"
    except Exception:
        last_job_status = "no_jobs_yet"

    try:
        vectors_count = QdrantClient().count_points()
    except Exception:
        vectors_count = None  # Qdrant không reachable, vẫn trả metrics khác bình thường

    return {
        "uptime": metrics_state.uptime_seconds,
        "total_requests": metrics_state.total_requests,
        "error_requests": metrics_state.error_requests,
        "error_rate": metrics_state.error_rate,
        "last_ingest_job_status": last_job_status,
        "vectors_count": vectors_count,
    }
