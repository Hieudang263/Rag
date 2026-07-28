"""
Scheduler (thay Celery Beat)
============================
Big-bang bỏ Celery → 2 việc định kỳ mà Beat từng gánh được re-home vào đây, chạy
bằng asyncio loop nhẹ (không phụ thuộc broker):

  1. **rclone sync + reconcile** (Slow-path): ``GoogleDriveSyncService.sync_folder()``
     tải file mới + dọn vector mồ côi (``_reconcile_deletions``). Với nhánh
     rclone+inotify, chính lần sync này là "đồng hồ" tạo file cho ``file_watcher`` bắt.
  2. **RAG Triad eval sampled**: ``run_evaluation_cycle()`` mỗi ``EVAL_INTERVAL``
     — giữ nguyên semantics lấy mẫu 5 lượt/15' như thời Beat (chỉ đổi trigger).

Cả hai là best-effort: 1 vòng lỗi chỉ log, không làm chết loop.
"""

from __future__ import annotations

import asyncio
import logging
import signal

from app.core.config import settings

logger = logging.getLogger(__name__)


class Scheduler:
    def __init__(self) -> None:
        self._running = False

    async def _gdrive_sync_loop(self) -> None:
        """Chu kỳ đồng bộ Drive (chỉ khi GDRIVE_ENABLED). Hai chế độ:
          - **stream** (``GDRIVE_STREAM_MODE=true``): detector lsjson-diff → phát event
            tham chiếu; worker tải-tạm từng file (KHÔNG mirror → chịu corpus lớn).
          - **mặc định**: ``rclone sync`` mirror toàn bộ + reconcile (hành vi cũ).
        """
        # Ưu tiên chu kỳ giây (near-real-time) nếu được set; fallback về phút.
        interval = (
            settings.gdrive_sync_interval_seconds
            or settings.gdrive_sync_interval_minutes * 60
        )
        stream = settings.gdrive_stream_mode
        if stream:
            from app.services.gdrive_change_detector import GDriveChangeDetector

            detector = GDriveChangeDetector()
            logger.info("Scheduler: gdrive STREAM mode (ephemeral, không mirror).")
        else:
            from app.services.gdrive_service import GoogleDriveSyncService

            service = GoogleDriveSyncService()

        while self._running:
            try:
                if stream:
                    await self._run_stream_cycle(detector)
                else:
                    res = await asyncio.to_thread(service.sync_folder)
                    logger.info(
                        "Scheduler: rclone sync xong (downloaded=%s, deleted=%s).",
                        res.get("downloaded"),
                        res.get("deleted"),
                    )
            except Exception as exc:  # noqa: BLE001 - best-effort
                logger.error("Scheduler: gdrive sync lỗi: %s", exc)
            await asyncio.sleep(interval)

    async def _run_stream_cycle(self, detector) -> None:
        """1 vòng ephemeral: diff Drive → nếu có thay đổi thì tạo 1 job theo dõi (để
        /jobs giám sát per-file) rồi phát event (emit-then-mark) kèm ``job_id``.

        ``set_docs_total`` được đặt TRƯỚC khi phát event → tránh worker nhanh finalize
        sớm khi docs_total còn 0."""
        import uuid

        from app.core.job_store import job_store

        changed, removed = await asyncio.to_thread(detector.compute_changes)
        total = len(changed) + len(removed)
        if total == 0:
            return

        job_id = f"gdrive-sync-{uuid.uuid4().hex[:8]}"
        job_store.create_job(job_id)
        job_store.set_docs_total(job_id, total)
        job_store.update_job_status(job_id, "running")

        for change in changed:
            await detector.emit_changed(change, job_id=job_id)
        for rel_path in removed:
            await detector.emit_removed(rel_path, job_id=job_id)

        logger.info(
            "Scheduler: phát %d thay đổi Drive (changed=%d, removed=%d) [job=%s].",
            total,
            len(changed),
            len(removed),
            job_id,
        )

    async def _eval_loop(self) -> None:
        """Chu kỳ chấm điểm RAG Triad sampled (chỉ khi EVAL_ENABLED)."""
        from app.services.evaluation_service import run_evaluation_cycle

        interval = settings.eval_interval_seconds
        while self._running:
            await asyncio.sleep(interval)  # chờ trước để có dữ liệu trong buffer
            try:
                result = await asyncio.to_thread(run_evaluation_cycle)
                logger.info("Scheduler: RAG Triad eval xong: %s", result)
            except Exception as exc:  # noqa: BLE001 - best-effort
                logger.error("Scheduler: eval lỗi: %s", exc)

    async def run_forever(self) -> None:
        self._running = True
        tasks: list[asyncio.Task] = []

        if settings.gdrive_enabled:
            effective_interval = (
                settings.gdrive_sync_interval_seconds
                or settings.gdrive_sync_interval_minutes * 60
            )
            tasks.append(asyncio.create_task(self._gdrive_sync_loop()))
            logger.info("Scheduler: bật gdrive-sync mỗi %ss.", effective_interval)
        else:
            logger.info("Scheduler: GDRIVE_ENABLED=false → bỏ qua rclone sync loop.")

        if settings.eval_enabled:
            tasks.append(asyncio.create_task(self._eval_loop()))
            logger.info(
                "Scheduler: bật RAG Triad eval mỗi %ss.", settings.eval_interval_seconds
            )
        else:
            logger.info("Scheduler: EVAL_ENABLED=false → bỏ qua eval loop.")

        if not tasks:
            logger.warning("Scheduler: không có loop nào được bật, đứng chờ.")
        try:
            await asyncio.gather(*tasks) if tasks else await self._idle()
        except asyncio.CancelledError:
            logger.info("Scheduler nhận tín hiệu hủy.")
        finally:
            self._running = False
            for t in tasks:
                t.cancel()

    async def _idle(self) -> None:
        while self._running:
            await asyncio.sleep(3600)

    def stop(self) -> None:
        self._running = False


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    scheduler = Scheduler()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, scheduler.stop)
    logger.info("Đang khởi chạy Scheduler process...")
    await scheduler.run_forever()


if __name__ == "__main__":
    asyncio.run(main())
