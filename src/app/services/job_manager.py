from datetime import datetime, timezone
from typing import Any

import redis

from app.core.config import settings
from app.schemas.job import Job, JobStatus


class InvalidTransitionError(Exception):
    """Raised when an invalid job state transition is attempted."""

    pass


class JobManager:
    """
    Manages job states using Redis.
    Ensures safe one-way transitions: QUEUED -> RUNNING -> SUCCEEDED | FAILED.
    """

    # Allowed transitions mapping
    ALLOWED_TRANSITIONS = {
        JobStatus.QUEUED: {JobStatus.RUNNING, JobStatus.FAILED},
        JobStatus.RUNNING: {JobStatus.SUCCEEDED, JobStatus.FAILED},
        JobStatus.SUCCEEDED: set(),  # Terminal state
        JobStatus.FAILED: set(),  # Terminal state
    }

    def __init__(self, redis_client: redis.Redis | None = None):
        """
        Initialize the JobManager.
        :param redis_client: Optional Redis client. If not provided,
            it will create one using settings.
        """
        self.redis = redis_client or redis.from_url(
            settings.redis_url, decode_responses=True
        )
        self.job_prefix = "job:"
        self.jobs_set_key = "all_jobs"

    def _get_key(self, job_id: str) -> str:
        return f"{self.job_prefix}{job_id}"

    def create_job(self, job_id: str) -> Job:
        """
        Create a new job with QUEUED status.
        :param job_id: Unique identifier for the job.
        :return: Created Job object.
        """
        key = self._get_key(job_id)
        if self.redis.exists(key):
            raise ValueError(f"Job {job_id} already exists.")

        job = Job(id=job_id, status=JobStatus.QUEUED)

        # Save to redis
        self.redis.set(key, job.model_dump_json())
        self.redis.sadd(self.jobs_set_key, job_id)

        return job

    def get_job(self, job_id: str) -> Job:
        """
        Retrieve a job by its ID.
        :param job_id: Unique identifier.
        :return: Job object.
        """
        key = self._get_key(job_id)
        data = self.redis.get(key)
        if not data:
            raise KeyError(f"Job {job_id} not found.")

        return Job.model_validate_json(data)

    def list_jobs(self) -> list[Job]:
        """
        List all jobs in the system.
        :return: List of Job objects.
        """
        job_ids = self.redis.smembers(self.jobs_set_key)
        jobs = []
        for j_id in job_ids:
            try:
                jobs.append(self.get_job(j_id))
            except KeyError:
                # Cleanup orphaned IDs
                self.redis.srem(self.jobs_set_key, j_id)

        # Sort by creation time (descending)
        jobs.sort(key=lambda j: j.created_at, reverse=True)
        return jobs

    def update_status(
        self,
        job_id: str,
        new_status: JobStatus,
        result: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> Job:
        """
        Update the status of a job, enforcing one-way transitions.
        :param job_id: The job to update.
        :param new_status: The new status.
        :param result: Optional result data (for SUCCEEDED).
        :param error: Optional error message (for FAILED).
        :return: Updated Job object.
        """
        job = self.get_job(job_id)

        # Transition Validation
        if (
            new_status not in self.ALLOWED_TRANSITIONS[job.status]
            and job.status != new_status
        ):
            raise InvalidTransitionError(
                f"Cannot transition job {job_id} from "
                f"{job.status.value} to {new_status.value}."
            )

        job.status = new_status
        job.updated_at = datetime.now(timezone.utc)

        if new_status == JobStatus.RUNNING and job.started_at is None:
            job.started_at = datetime.now(timezone.utc)
        elif (
            new_status in {JobStatus.SUCCEEDED, JobStatus.FAILED}
            and job.finished_at is None
        ):
            job.finished_at = datetime.now(timezone.utc)
        if result is not None:
            job.result = result
        if error is not None:
            job.error = error

        # Save to redis
        self.redis.set(self._get_key(job_id), job.model_dump_json())
        return job
