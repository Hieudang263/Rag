import json
import os
from datetime import UTC, datetime

import redis


def get_redis_client():
    redis_url = os.environ.get("CELERY_BROKER_URL", "redis://redis:6379/0")
    return redis.from_url(redis_url)


class JobStore:
    def __init__(self):
        self.redis = get_redis_client()

    def _now(self):
        return datetime.now(UTC).isoformat()

    def create_job(self, job_id: str):
        job_data = {
            "id": job_id,
            "status": "queued",
            "created_at": self._now(),
            "started_at": "",
            "ended_at": "",
            "files_found": 0,
            "files_processed": 0,
            "total_chunks_upserted": 0,
            "errors": "[]",
        }
        self.redis.hset(f"job:{job_id}", mapping=job_data)

    def update_job_status(self, job_id: str, status: str):
        update_data = {"status": status}
        if status == "running":
            update_data["started_at"] = self._now()
        elif status in ["succeeded", "failed"]:
            update_data["ended_at"] = self._now()

        self.redis.hset(f"job:{job_id}", mapping=update_data)

    def get_job(self, job_id: str) -> dict:
        data = self.redis.hgetall(f"job:{job_id}")
        if not data:
            return None

        # Decode bytes to string and deserialize JSON if needed
        job_info = {k.decode("utf-8"): v.decode("utf-8") for k, v in data.items()}
        if "errors" in job_info:
            job_info["errors"] = json.loads(job_info["errors"])
        for int_field in ["files_found", "files_processed", "total_chunks_upserted"]:
            if int_field in job_info:
                job_info[int_field] = int(job_info[int_field])

        return job_info

    def increment_metric(self, job_id: str, field: str, amount: int = 1):
        self.redis.hincrby(f"job:{job_id}", field, amount)

    def append_error(self, job_id: str, error_detail: dict):
        # We fetch the current errors list, append, and save.
        # Note: In a highly concurrent scenario, this might need a Lua script.
        # For simplicity, we keep it in the Hash for now.
        job_key = f"job:{job_id}"
        current_errors = self.redis.hget(job_key, "errors")
        if current_errors:
            errors = json.loads(current_errors.decode("utf-8"))
        else:
            errors = []
        errors.append(error_detail)
        self.redis.hset(job_key, "errors", json.dumps(errors))


job_store = JobStore()
