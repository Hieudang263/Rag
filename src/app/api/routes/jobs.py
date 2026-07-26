from datetime import datetime

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel

from app.core.job_store import job_store

router = APIRouter(prefix="/jobs", tags=["jobs"])


class JobFileStatus(BaseModel):
    filename: str
    status: str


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
    docs_skipped: int = 0
    docs_updated: int = 0
    error_message: str | None = None
    files: list[JobFileStatus] = []


class JobFilesResponse(BaseModel):
    job_id: str
    total_files: int
    files: list[JobFileStatus]


class JobListResponse(BaseModel):
    total_count: int
    items: list[JobDetailResponse]
    limit: int
    offset: int


def map_job_info(job_info: dict, include_files: bool = False) -> JobDetailResponse:
    # Handle datetime conversion for optional fields which might be empty string
    started_at = None
    if job_info.get("started_at"):
        started_at = datetime.fromisoformat(job_info["started_at"])

    finished_at = None
    if job_info.get("finished_at"):
        finished_at = datetime.fromisoformat(job_info["finished_at"])

    files: list[JobFileStatus] = []
    if include_files:
        files_map = job_store.get_job_files(job_info["job_id"])
        files = [
            JobFileStatus(filename=f, status=s) for f, s in sorted(files_map.items())
        ]

    return JobDetailResponse(
        job_id=job_info["job_id"],
        status=job_info["status"],
        created_at=datetime.fromisoformat(job_info["created_at"]),
        started_at=started_at,
        finished_at=finished_at,
        duration_seconds=job_info.get("duration_seconds", 0.0),
        docs_total=job_info.get("docs_total", 0),
        docs_processed=job_info.get("docs_processed", 0),
        docs_failed=job_info.get("docs_failed", 0),
        docs_skipped=job_info.get("docs_skipped", 0),
        docs_updated=job_info.get("docs_updated", 0),
        error_message=job_info.get("error_message") or None,
        files=files,
    )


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
) -> JobListResponse:
    all_jobs = job_store.list_jobs()

    if job_status:
        all_jobs = [j for j in all_jobs if j.get("status") == job_status]

    total_count = len(all_jobs)
    paginated_jobs = all_jobs[offset : offset + limit]

    items = [map_job_info(job) for job in paginated_jobs]

    return JobListResponse(
        total_count=total_count, items=items, limit=limit, offset=offset
    )


@router.get(
    "/{job_id}",
    response_model=JobDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Lấy thông tin chi tiết tác vụ",
    description="Trả về JSON thông tin chi tiết job kèm danh sách file.",
)
def get_job(job_id: str) -> JobDetailResponse:
    job = job_store.get_job(job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"Job {job_id} not found."
        )

    return map_job_info(job, include_files=True)


@router.get(
    "/{job_id}/files",
    response_model=JobFilesResponse,
    status_code=status.HTTP_200_OK,
    summary="Lấy trạng thái chi tiết của từng file trong tác vụ",
    description="Trả về danh sách từng file trong job kèm trạng thái xử lý.",
)
def get_job_files(job_id: str) -> JobFilesResponse:
    job = job_store.get_job(job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"Job {job_id} not found."
        )

    files_map = job_store.get_job_files(job_id)
    files = [JobFileStatus(filename=f, status=s) for f, s in sorted(files_map.items())]
    return JobFilesResponse(
        job_id=job_id,
        total_files=len(files),
        files=files,
    )


class RetryJobResponse(BaseModel):
    new_job_id: str
    message: str


@router.post(
    "/{job_id}/retry",
    response_model=RetryJobResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Thử lại một tác vụ thất bại",
    description=(
        "Tạo job_id mới (liên kết retry_of) và phát lại per-file event vào Kafka "
        "`document-file-events`."
    ),
)
async def retry_job(job_id: str) -> RetryJobResponse:
    from app.core.config import settings
    from app.services.ingestion_dispatch import (
        FolderBusyError,
        KafkaEmitError,
        start_batch_ingestion,
    )
    from app.services.reader_service import FolderReader

    old_job = job_store.get_job(job_id)
    if not old_job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"Job {job_id} not found."
        )

    if old_job.get("status") in ("running", "queued"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot retry a job that is currently {old_job.get('status')}.",
        )
    elif old_job.get("status") != "failed":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Only FAILED jobs can be retried. "
                f"Current status is {old_job.get('status')}."
            ),
        )

    sources = FolderReader(settings.ingest_folder).list_sources()
    try:
        result = await start_batch_ingestion(sources, retry_of=job_id)
    except FolderBusyError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    except KafkaEmitError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Không thể phát event vào Kafka: {exc}",
        ) from exc

    return RetryJobResponse(
        new_job_id=result["job_id"],
        message="Job retried and enqueued successfully.",
    )
