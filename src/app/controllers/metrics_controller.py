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

    try:
        # Số TÀI LIỆU VẬT LÝ duy nhất (khác vectors_count = số CHUNK), đếm
        # theo content_hash — count_unique_documents() (KHÁC get_all_sources(),
        # vốn đếm cả source_aliases như path riêng) nên 1 tài liệu trùng nội
        # dung ingest từ nhiều nguồn (vd cùng file qua cả Drive lẫn Telegram)
        # chỉ tính 1 lần.
        total_documents = QdrantClient().count_unique_documents()
    except Exception:
        total_documents = None

    return {
        "uptime": metrics_state.uptime_seconds,
        "total_requests": metrics_state.total_requests,
        "error_requests": metrics_state.error_requests,
        "error_rate": metrics_state.error_rate,
        "last_ingest_job_status": last_job_status,
        "vectors_count": vectors_count,
        "total_documents": total_documents,
    }
