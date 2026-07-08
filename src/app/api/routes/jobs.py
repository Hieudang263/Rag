from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel

from app.services.job_manager import JobManager

router = APIRouter(prefix="/jobs", tags=["jobs"])


class JobDetailResponse(BaseModel):
    job_id: str
    status: str
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    duration_seconds: float | None = None
    docs_total: int = 0
    docs_processed: int = 0
    docs_failed: int = 0
    error_message: str | None = None


class JobListResponse(BaseModel):
    total_count: int
    items: list[JobDetailResponse]
    limit: int
    offset: int


def get_job_manager() -> JobManager:
    return JobManager()


@router.get(
    "",
    response_model=JobListResponse,
    status_code=status.HTTP_200_OK,
    summary="Lấy danh sách các tác vụ",
    description="Trả về danh sách các tác vụ có phân trang và filter theo status.",
)
def list_jobs(
    job_status: str | None = Query(None, alias="status"),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    job_manager: JobManager = Depends(get_job_manager),  # noqa: B008
) -> JobListResponse:
    all_jobs = job_manager.list_jobs()

    if job_status:
        all_jobs = [j for j in all_jobs if j.status.value == job_status]

    total_count = len(all_jobs)
    paginated_jobs = all_jobs[offset : offset + limit]

    items = []
    for job in paginated_jobs:
        duration_seconds = None
        if job.started_at:
            end_time = job.finished_at or datetime.now(UTC)
            duration_seconds = (end_time - job.started_at).total_seconds()

        result = job.result or {}
        docs_total = result.get("docs_total", 0)
        docs_processed = result.get("docs_processed", 0)
        docs_failed = result.get("docs_failed", 0)

        items.append(
            JobDetailResponse(
                job_id=job.id,
                status=job.status.value,
                created_at=job.created_at,
                started_at=job.started_at,
                finished_at=job.finished_at,
                duration_seconds=duration_seconds,
                docs_total=docs_total,
                docs_processed=docs_processed,
                docs_failed=docs_failed,
                error_message=job.error,
            )
        )

    return JobListResponse(
        total_count=total_count, items=items, limit=limit, offset=offset
    )


@router.get(
    "/{job_id}",
    response_model=JobDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Lấy thông tin chi tiết tác vụ",
    description="Trả về JSON gồm 10 trường thông tin chi tiết của một job.",
)
def get_job(
    job_id: str, job_manager: JobManager = Depends(get_job_manager)  # noqa: B008
) -> JobDetailResponse:
    try:
        job = job_manager.get_job(job_id)
    except KeyError as err:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"Job {job_id} not found."
        ) from err

    duration_seconds = None
    if job.started_at:
        end_time = job.finished_at or datetime.now(UTC)
        duration_seconds = (end_time - job.started_at).total_seconds()

    result = job.result or {}
    docs_total = result.get("docs_total", 0)
    docs_processed = result.get("docs_processed", 0)
    docs_failed = result.get("docs_failed", 0)

    return JobDetailResponse(
        job_id=job.id,
        status=job.status.value,
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
        duration_seconds=duration_seconds,
        docs_total=docs_total,
        docs_processed=docs_processed,
        docs_failed=docs_failed,
        error_message=job.error,
    )


class RetryJobResponse(BaseModel):
    new_job_id: str
    message: str


@router.post(
    "/{job_id}/retry",
    response_model=RetryJobResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Thử lại một tác vụ thất bại",
    description="Tạo một job_id mới từ job thất bại và đẩy task vào Celery queue.",
)
def retry_job(
    job_id: str, job_manager: JobManager = Depends(get_job_manager)  # noqa: B008
) -> RetryJobResponse:
    import uuid

    from app.core.celery_app import celery_app
    from app.schemas.job import JobStatus

    try:
        old_job = job_manager.get_job(job_id)
    except KeyError as err:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"Job {job_id} not found."
        ) from err

    if old_job.status in (JobStatus.RUNNING, JobStatus.QUEUED):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot retry a job that is currently {old_job.status.value}.",
        )
    elif old_job.status != JobStatus.FAILED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Only FAILED jobs can be retried. "
                f"Current status is {old_job.status.value}."
            ),
        )

    new_job_id = f"retry-{uuid.uuid4().hex[:8]}-{job_id}"
    job_manager.create_job(new_job_id)

    # Push task to celery
    celery_app.send_task("app.tasks.ingest_task", args=[new_job_id])

    return RetryJobResponse(
        new_job_id=new_job_id,
        message="Job retried and enqueued successfully.",
    )
