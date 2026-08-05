import hashlib
import logging
import os
from datetime import datetime

import redis

from app.core.config import settings

logger = logging.getLogger(__name__)

LUA_STATE_TRANSITION = """
local job_key = KEYS[1]
local current_status = redis.call('HGET', job_key, 'status')
if not current_status then
    return 0 -- Key doesn't exist or expired
end

local target_status = ARGV[1]
local timestamp = ARGV[2]

-- Valid transitions: queued -> running -> succeeded/failed
-- Also allow forced queued -> failed (e.g. if apply_async fails)
local valid = false
if current_status == 'queued' and (
    target_status == 'running' or target_status == 'failed'
) then
    valid = true
elseif current_status == 'running' and (
    target_status == 'succeeded' or target_status == 'failed'
) then
    valid = true
end

if valid then
    if target_status == 'running' then
        redis.call('HSET', job_key, 'status', target_status, 'started_at', timestamp)
    else
        -- succeeded or failed
        redis.call('HSET', job_key, 'status', target_status, 'finished_at', timestamp)
    end
    -- Reset TTL to 24h (86400) on any status update
    redis.call('EXPIRE', job_key, 86400)
    return 1
end

return 0
"""

LUA_RELEASE_LOCK = """
if redis.call("get", KEYS[1]) == ARGV[1] then
    return redis.call("del", KEYS[1])
else
    return 0
end
"""


def get_redis_client():
    redis_url = os.environ.get(
        "CELERY_BROKER_URL", os.environ.get("REDIS_URL", settings.redis_url)
    )
    # socket_timeout/socket_connect_timeout BẮT BUỘC set — mặc định redis-py
    # không có timeout, nên khi Redis chết giữa chừng, mọi lệnh (hgetall/get/
    # publish...) TREO VÔ THỜI HẠN thay vì raise ConnectionError. Hậu quả từng
    # gặp thật: request FastAPI kẹt hàng chục giây, kéo theo Promise.allSettled
    # phía frontend đứng khựng theo (xem health_monitor.py/connector_status.py).
    return redis.from_url(
        redis_url, socket_timeout=3, socket_connect_timeout=3
    )


class JobStore:
    def __init__(self):
        self.redis = get_redis_client()
        self._state_transition_script = self.redis.register_script(LUA_STATE_TRANSITION)
        self._release_lock_script = self.redis.register_script(LUA_RELEASE_LOCK)

    def acquire_folder_lock(self, folder_path: str, job_id: str) -> bool:
        normalized_path = os.path.normpath(folder_path)
        path_hash = hashlib.sha256(normalized_path.encode("utf-8")).hexdigest()
        lock_key = f"ingest:lock:{path_hash}"
        # SET NX EX 21600 (6 hours)
        return bool(self.redis.set(lock_key, job_id, nx=True, ex=21600))

    def release_folder_lock(self, folder_path: str, job_id: str) -> bool:
        normalized_path = os.path.normpath(folder_path)
        path_hash = hashlib.sha256(normalized_path.encode("utf-8")).hexdigest()
        lock_key = f"ingest:lock:{path_hash}"
        return bool(self._release_lock_script(keys=[lock_key], args=[job_id]))

    def _now(self):
        return datetime.now().astimezone().isoformat()

    def create_job(self, job_id: str, retry_of: str = ""):
        job_data = {
            "job_id": job_id,
            "status": "queued",
            "created_at": self._now(),
            "started_at": "",
            "finished_at": "",
            "duration_seconds": "0.0",
            "docs_total": 0,
            "docs_processed": 0,
            "docs_failed": 0,
            "docs_skipped": 0,
            "docs_updated": 0,
            "error_message": "",
            "retry_of": retry_of,
        }
        job_key = f"job:{job_id}"
        self.redis.hset(job_key, mapping=job_data)
        self.redis.expire(job_key, 86400)
        logger.info("Job Redis '%s' đã tạo [retry_of=%s]", job_id, retry_of or "-")

    def update_job_status(
        self, job_id: str, status: str, error_message: str = None
    ) -> bool:
        """
        Atomically transitions the job state using Lua script.
        Returns True if successful, False if invalid transition or key expired.
        """
        job_key = f"job:{job_id}"
        result = self._state_transition_script(
            keys=[job_key], args=[status, self._now()]
        )
        logger.info(
            "Job '%s' chuyển trạng thái → '%s' [%s]",
            job_id,
            status,
            "OK" if result else "bị từ chối (invalid transition hoặc job hết hạn)",
        )

        # If the state transitioned successfully and there's an error message,
        # we can set it now
        if result == 1 and error_message:
            self.redis.hset(job_key, "error_message", error_message)

        # If finalizing, calculate duration_seconds locally and update
        if result == 1 and status in ("succeeded", "failed"):
            self._update_duration(job_id)

        return bool(result)

    def _update_duration(self, job_id: str):
        job_key = f"job:{job_id}"
        started, finished = self.redis.hmget(job_key, ["started_at", "finished_at"])
        if (
            started
            and finished
            and started.decode("utf-8")
            and finished.decode("utf-8")
        ):
            try:
                t_start = datetime.fromisoformat(started.decode("utf-8"))
                t_end = datetime.fromisoformat(finished.decode("utf-8"))
                duration = (t_end - t_start).total_seconds()
                self.redis.hset(job_key, "duration_seconds", str(round(duration, 3)))
            except Exception:
                pass

    def finalize_job(
        self,
        job_id: str,
        status: str,
        docs_processed: int,
        docs_failed: int,
        docs_skipped: int,
        docs_updated: int,
        error_message: str = "",
    ):
        """
        Finalizer callback to record metrics and close the state.
        """
        job_key = f"job:{job_id}"
        if self.redis.exists(job_key):
            self.redis.hset(
                job_key,
                mapping={
                    "docs_processed": docs_processed,
                    "docs_failed": docs_failed,
                    "docs_skipped": docs_skipped,
                    "docs_updated": docs_updated,
                },
            )
            self.update_job_status(job_id, status, error_message)

    def set_docs_total(self, job_id: str, docs_total: int):
        job_key = f"job:{job_id}"
        if self.redis.exists(job_key):
            self.redis.hset(job_key, "docs_total", docs_total)
            logger.info("Job '%s': docs_total=%d", job_id, docs_total)

    _RESULT_FIELD = {
        "processed": "docs_processed",
        "failed": "docs_failed",
        "skipped": "docs_skipped",
        "updated": "docs_updated",
    }

    def increment_and_maybe_finalize(
        self, job_id: str, result: str, folder_path: str | None = None
    ) -> None:
        """Streaming per-file: cộng 1 vào counter tương ứng (``processed``/``failed``/
        ``skipped``/``updated``), rồi TỰ finalize job (succeeded/failed) + nhả folder
        lock khi tổng đã xử lý == ``docs_total``.

        Thay cho cơ chế chord ``finalize_ingest_job`` của Celery. An toàn với nhiều
        worker song song: ``HINCRBY`` atomic + state-machine Lua chỉ cho 1 lần
        running→final, nên chỉ 1 worker finalize thật, các worker khác no-op."""
        field = self._RESULT_FIELD.get(result)
        if not field:
            return
        job_key = f"job:{job_id}"
        if not self.redis.exists(job_key):
            return

        self.redis.hincrby(job_key, field, 1)
        self.redis.expire(job_key, 86400)

        raw = self.redis.hmget(
            job_key,
            [
                "docs_total",
                "docs_processed",
                "docs_failed",
                "docs_skipped",
                "docs_updated",
                "status",
            ],
        )

        def _int(v) -> int:
            try:
                return int(v.decode("utf-8") if isinstance(v, bytes) else v)
            except (ValueError, TypeError, AttributeError):
                return 0

        docs_total = _int(raw[0])
        done_count = _int(raw[1]) + _int(raw[2]) + _int(raw[3]) + _int(raw[4])
        failed = _int(raw[2])
        status = raw[5].decode("utf-8") if isinstance(raw[5], bytes) else (raw[5] or "")

        if docs_total > 0 and done_count >= docs_total and status == "running":
            final_status = "failed" if failed > 0 else "succeeded"
            # Lua đảm bảo chỉ transition 1 lần → chỉ 1 worker finalize thật.
            if self.update_job_status(job_id, final_status):
                if folder_path:
                    self.release_folder_lock(folder_path, job_id)

    def set_file_status(self, job_id: str, filename: str, status: str) -> None:
        """Lưu/cập nhật trạng thái của từng file trong job."""
        if not job_id or not filename:
            return
        try:
            files_key = f"job_files:{job_id}"
            self.redis.hset(files_key, filename, status)
            self.redis.expire(files_key, 86400)
            logger.info("[job:%s] '%s' → %s", job_id, filename, status)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Lỗi set_file_status cho job %s: %s", job_id, exc)

    def get_job_files(self, job_id: str) -> dict[str, str]:
        """Lấy toàn bộ danh sách trạng thái từng file của một job."""
        if not job_id:
            return {}
        try:
            data = self.redis.hgetall(f"job_files:{job_id}")
            if not data:
                return {}
            return {k.decode("utf-8"): v.decode("utf-8") for k, v in data.items()}
        except Exception as exc:  # noqa: BLE001
            logger.warning("Lỗi get_job_files cho job %s: %s", job_id, exc)
            return {}

    def get_job(self, job_id: str) -> dict | None:
        try:
            data = self.redis.hgetall(f"job:{job_id}")
        except Exception as exc:  # noqa: BLE001
            logger.warning("Lỗi get_job cho job %s: %s", job_id, exc)
            return None
        if not data:
            return None

        # Decode bytes to string
        job_info = {k.decode("utf-8"): v.decode("utf-8") for k, v in data.items()}

        # Parse numeric types appropriately
        for int_field in [
            "docs_total",
            "docs_processed",
            "docs_failed",
            "docs_skipped",
            "docs_updated",
        ]:
            if int_field in job_info:
                job_info[int_field] = int(job_info[int_field])

        if "duration_seconds" in job_info:
            try:
                job_info["duration_seconds"] = float(job_info["duration_seconds"])
            except ValueError:
                job_info["duration_seconds"] = 0.0

        return job_info

    def list_jobs(self) -> list[dict]:
        jobs = []
        for key in self.redis.scan_iter("job:*"):
            job_id = key.decode("utf-8").split("job:")[1]
            job_info = self.get_job(job_id)
            if job_info:
                jobs.append(job_info)
        jobs.sort(key=lambda j: j.get("created_at", ""), reverse=True)
        return jobs

    def has_running_jobs(self, prefix: str = "") -> bool:
        """Kiểm tra có job nào đang running hoặc queued không."""
        for key in self.redis.scan_iter(f"job:{prefix}*"):
            status = self.redis.hget(key, "status")
            if status and status.decode("utf-8") in ("running", "queued"):
                return True
        return False


job_store = JobStore()
