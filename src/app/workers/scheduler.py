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

  3. **DLQ replay** (``_dlq_replay_loop``): phát lại vào Kafka các file rơi DLQ
     vì Qdrant sập (lịch 3'/6'/12', tối đa 3 lần — xem ``app.services.dlq_replay``).
     Cùng nguyên tắc best-effort: tick lỗi chỉ log, không chết loop.
"""

from __future__ import annotations

import asyncio
import json
import logging
import signal
import time

from app.clients.kafka_client import kafka_producer
from app.core.config import settings
from app.services import connector_status

logger = logging.getLogger(__name__)

# Margin an toàn khi tính chu kỳ gia hạn kênh GDrive push notification theo
# `expiration` THẬT Google trả về (không hardcode GDRIVE_CHANNEL_RENEW_HOURS
# làm chu kỳ cứng — xem _renew_delay_seconds()).
_GDRIVE_RENEW_SAFETY_RATIO = 0.8
_GDRIVE_RENEW_MIN_SECONDS = 60.0

# Nhịp tick của _dlq_replay_loop — đủ mịn so với đơn vị PHÚT của lịch backoff
# (3'/6'/12') trong app.services.dlq_replay.
_DLQ_REPLAY_TICK_SECONDS = 30.0


def _renew_delay_seconds(expiration_ms: int | None, ceiling_seconds: float) -> float:
    """Số giây nên chờ tới lần gia hạn kênh GDrive kế tiếp.

    - ``expiration_ms=None`` (chưa từng đăng ký kênh / đọc lỗi) → dùng
      ``ceiling_seconds`` nguyên vẹn — fallback về đúng hành vi cũ, không hồi quy.
    - Có giá trị → gia hạn ở 80% thời lượng còn lại tới lúc hết hạn (margin an
      toàn, tránh sát nút bị Google cắt trước khi kịp gia hạn), kẹp trong
      [``_GDRIVE_RENEW_MIN_SECONDS``, ``ceiling_seconds``] — không renew quá dày
      (sàn) và không vượt trần cấu hình ``GDRIVE_CHANNEL_RENEW_HOURS``.
    """
    if expiration_ms is None:
        return ceiling_seconds
    remaining = expiration_ms / 1000 - time.time()
    if remaining <= 0:
        return _GDRIVE_RENEW_MIN_SECONDS
    return max(
        _GDRIVE_RENEW_MIN_SECONDS,
        min(remaining * _GDRIVE_RENEW_SAFETY_RATIO, ceiling_seconds),
    )


class Scheduler:
    def __init__(self) -> None:
        self._running = False

    async def _gdrive_sync_loop(self) -> None:
        """Chu kỳ đồng bộ Drive (chỉ khi GDRIVE_ENABLED). Hai chế độ:
        - **stream** (``GDRIVE_STREAM_MODE=true``): detector lsjson-diff → phát event
          tham chiếu; worker tải-tạm từng file (KHÔNG mirror → chịu corpus lớn).
        - **mặc định**: ``rclone sync`` mirror toàn bộ + reconcile (hành vi cũ).
        """
        # Webhook đã lo phần near-real-time → poll chỉ còn làm lưới an toàn (chậm
        # hơn). Không có webhook thì poll vẫn là đường chính: ưu tiên chu kỳ giây
        # (near-real-time) nếu được set, fallback về phút.
        if settings.gdrive_webhook_enabled:
            interval = settings.gdrive_poll_fallback_seconds
        else:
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
                # rclone lsjson/sync chạy trót lọt = credentials + kết nối Drive OK.
                connector_status.report("gdrive", True, "kết nối Drive OK")
            except Exception as exc:  # noqa: BLE001 - best-effort
                logger.error("Scheduler: gdrive sync lỗi: %s", exc)
                connector_status.report("gdrive", False, str(exc)[:200])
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

    async def _gdrive_watch_loop(self) -> None:
        """Đăng ký kênh Drive Push Notification (real-time), gia hạn TRƯỚC khi
        Google hết hạn kênh — chu kỳ tính ĐỘNG theo `expiration` THẬT Google trả
        về (``_renew_delay_seconds``), KHÔNG hardcode ``GDRIVE_CHANNEL_RENEW_HOURS``
        làm chu kỳ cứng nữa (giá trị đó giờ chỉ là trần trên). Trước đây kênh Google
        mặc định chỉ cấp ~1h nhưng code chờ đủ 12h mới gia hạn → có tới ~11h/chu kỳ
        webhook coi như chết mà không ai biết, mọi sync rơi hết vào poll
        (``_gdrive_sync_loop``, vẫn chạy song song làm lưới an toàn chậm hơn)."""
        from app.services.gdrive_watch_service import GDriveWatchService

        watch = GDriveWatchService()
        renew_ceiling_seconds = settings.gdrive_channel_renew_hours * 3600
        # Retry nhanh hơn (10s) nếu đăng ký thất bại (vd tunnel vừa khởi tạo),
        # thay vì phải chờ tới trần.
        retry_seconds = 10
        renew_lock = asyncio.Lock()

        async def _renew(reason: str) -> int | None:
            """Trả `expiration_ms` nếu gia hạn thành công, `None` nếu thất bại.

            Gộp `renew_channel()` (stop+register) VÀ đọc lại expiration trong
            CÙNG 1 `asyncio.to_thread`, dưới CÙNG 1 lock — tránh trường hợp 1 lần
            renew khác (từ `_on_tunnel_url_changed`) chen vào đúng lúc đọc, thấy
            Redis vừa bị `stop_channel()` xoá nhưng `register_channel()` chưa kịp
            ghi lại (đọc `None` giả, lại rơi về trần y hệt bug cũ)."""
            async with renew_lock:

                def _do_renew() -> int | None:
                    ok = watch.renew_channel()
                    return watch.get_channel_expiration_ms() if ok else None

                expiration_ms = await asyncio.to_thread(_do_renew)
                if expiration_ms is not None:
                    logger.info("Scheduler: kênh GDrive push sẵn sàng (%s).", reason)
                else:
                    logger.warning(
                        "Scheduler: đăng ký kênh GDrive push thất bại (%s).", reason
                    )
                return expiration_ms

        async def _periodic() -> None:
            while self._running:
                expiration_ms = await _renew("định kỳ")
                # Thất bại → thử lại nhanh, KHÔNG đoán delay từ expiration cũ/None.
                sleep_time = (
                    _renew_delay_seconds(expiration_ms, renew_ceiling_seconds)
                    if expiration_ms is not None
                    else retry_seconds
                )
                logger.info(
                    "Scheduler: gia hạn kênh GDrive lần kế trong %.0fs.", sleep_time
                )
                await asyncio.sleep(sleep_time)

        async def _on_tunnel_url_changed() -> None:
            """tunnel_registrar tự dò URL cloudflared đổi (mỗi lần restart) →
            đăng ký lại kênh NGAY, không cần dán tay .env / chờ chu kỳ gia hạn.

            Redis chết giữa chừng -> pubsub.get_message() ném ConnectionError.
            PHẢI tự bắt + tự kết nối lại ở ĐÂY: nếu để văng ra ngoài, exception
            sẽ leo lên asyncio.gather(*tasks) ở run_forever() (không có
            return_exceptions=True) và kéo sập TOÀN BỘ loop khác (S3/email/
            telegram/dlq_replay) dù chúng không liên quan gì tới Redis."""
            while self._running:
                try:
                    pubsub = watch.redis.pubsub()
                    await asyncio.to_thread(pubsub.subscribe, "gdrive:webhook_url_changed")
                    try:
                        while self._running:
                            message = await asyncio.to_thread(
                                pubsub.get_message, timeout=1.0
                            )
                            if message and message.get("type") == "message":
                                await _renew("URL tunnel đổi")
                    finally:
                        await asyncio.to_thread(pubsub.close)
                except Exception as exc:  # noqa: BLE001 - Redis tạm chết, tự thử lại
                    logger.error(
                        "Scheduler: pubsub gdrive lỗi (%s) — thử kết nối lại sau 5s.",
                        exc,
                    )
                    await asyncio.sleep(5)

        await asyncio.gather(_periodic(), _on_tunnel_url_changed())

    async def _s3_watch_loop(self) -> None:
        """Long-poll SQS (S3 Event Notification) — real-time, KHÔNG polling định kỳ.
        ``poll_once()`` tự block bên trong tới khi có message hoặc hết wait-time, nên
        vòng lặp này gọi lại NGAY, không cần asyncio.sleep() giữa các lần gọi."""
        from app.services.s3_watch_service import S3WatchService

        service = S3WatchService()
        while self._running:
            try:
                n = await service.poll_once()
                if n:
                    logger.info("Scheduler: S3 watch phát %d event.", n)
                connector_status.report("s3", True, "SQS long-poll OK")
            except Exception as exc:  # noqa: BLE001 - best-effort
                logger.error("Scheduler: S3 watch lỗi: %s", exc)
                connector_status.report("s3", False, str(exc)[:200])
                # Backoff nhỏ chỉ khi LỖI (vd LocalStack/SQS tạm chết) — đường bình
                # thường KHÔNG sleep, vì receive_message tự long-poll rồi.
                await asyncio.sleep(5)

    async def _telegram_watch_loop(self) -> None:
        """Đăng ký webhook Telegram lúc khởi động, rồi lắng nghe kênh pub/sub mà
        ``tunnel_registrar`` phát khi URL cloudflared đổi để đăng ký lại NGAY.

        Khác Drive: webhook Telegram KHÔNG hết hạn → KHÔNG cần vòng renew định kỳ
        (chỉ 1 sub-task, không phải 2 như ``_gdrive_watch_loop``). Tái dùng ĐÚNG
        kênh pub/sub ``gdrive:webhook_url_changed`` — kênh này phát cho MỌI webhook
        chung tunnel, không riêng Drive dù tên còn mang tiền tố lịch sử."""
        from app.services.telegram_watch_service import TelegramWatchService

        watch = TelegramWatchService()

        async def _register(reason: str) -> bool:
            ok = await asyncio.to_thread(watch.register_webhook)
            if ok:
                logger.info("Scheduler: webhook Telegram sẵn sàng (%s).", reason)
                connector_status.report("telegram", True, "webhook đã đăng ký")
                return True
            else:
                logger.warning(
                    "Scheduler: đăng ký webhook Telegram thất bại (%s).", reason
                )
                connector_status.report(
                    "telegram", False, "đăng ký webhook thất bại (token/tunnel?)"
                )
                return False

        while self._running:
            if await _register("khởi động"):
                break
            await asyncio.sleep(5)

        # Redis chết giữa chừng -> pubsub.get_message() ném ConnectionError. PHẢI
        # tự bắt + tự kết nối lại ở ĐÂY: nếu để văng ra ngoài, exception sẽ leo
        # lên asyncio.gather(*tasks) ở run_forever() (không có
        # return_exceptions=True) và kéo sập TOÀN BỘ loop khác (S3/email/gdrive/
        # dlq_replay) dù chúng không liên quan gì tới Redis.
        while self._running:
            try:
                pubsub = watch.redis.pubsub()
                await asyncio.to_thread(pubsub.subscribe, "gdrive:webhook_url_changed")
                try:
                    while self._running:
                        message = await asyncio.to_thread(
                            pubsub.get_message, timeout=1.0
                        )
                        if message and message.get("type") == "message":
                            await _register("URL tunnel đổi")
                finally:
                    await asyncio.to_thread(pubsub.close)
            except Exception as exc:  # noqa: BLE001 - Redis tạm chết, tự thử lại
                logger.error(
                    "Scheduler: pubsub telegram lỗi (%s) — thử kết nối lại sau 5s.",
                    exc,
                )
                await asyncio.sleep(5)

    async def _email_watch_loop(self) -> None:
        """IMAP IDLE — real-time, KHÔNG cron/poll định kỳ. ``idle_cycle()`` tự
        block tới khi có mail mới HOẶC hết ~29 phút (giới hạn RFC 2177, không phải
        lựa chọn tùy ý) — vòng lặp này gọi lại NGAY trong điều kiện bình thường,
        không cần asyncio.sleep() giữa các lần gọi."""
        from app.services.email_watch_service import EmailWatchService

        service = EmailWatchService()
        while self._running:
            try:
                n = await service.idle_cycle()
                if n:
                    logger.info("Scheduler: Email watch phát %d event.", n)
                connector_status.report("email", True, "IMAP IDLE OK")
            except Exception as exc:  # noqa: BLE001 - best-effort
                logger.error("Scheduler: Email watch lỗi: %s", exc)
                connector_status.report("email", False, str(exc)[:200])
                # Backoff chỉ khi LỖI (vd mất kết nối IMAP) — đường bình thường
                # KHÔNG sleep, vì idle_check tự block rồi.
                await asyncio.sleep(30)

    async def _dlq_replay_loop(self) -> None:
        """Phát lại các file đã tới hạn retry vào ĐÚNG topic gốc
        (``document-file-events``) — ``ingest_worker`` xử lý y hệt message
        thường (idempotent nhờ point-id xác định). Xem ``app.services.dlq_replay``
        cho toàn bộ logic đếm lần/lịch hẹn giờ; loop này chỉ đọc due() + phát."""
        from app.services import dlq_replay

        while self._running:
            try:
                for doc_id, item in dlq_replay.due():
                    try:
                        value = json.loads(item.get("raw_payload", ""))
                    except Exception:  # noqa: BLE001 - payload hỏng, không cứu được
                        logger.error(
                            "dlq_replay: raw_payload hỏng '%s' — bỏ.", doc_id
                        )
                        dlq_replay.clear(doc_id)
                        continue
                    # Kafka lỗi ở đây -> KHÔNG mark_replayed -> item còn nguyên
                    # trong ZSET, tick sau tự thử lại (không tiêu lượt retry Qdrant).
                    await kafka_producer.send_event(
                        topic=settings.kafka_topic_file_events,
                        value=value,
                        key=doc_id,
                    )
                    dlq_replay.mark_replayed(doc_id)
                    logger.info(
                        "dlq_replay: đã phát lại '%s' (lần %s/%d).",
                        doc_id,
                        item.get("retry_count"),
                        3,
                    )
            except Exception as exc:  # noqa: BLE001 - best-effort, không chết loop
                logger.error("dlq_replay: vòng lặp lỗi: %s", exc)
            await asyncio.sleep(_DLQ_REPLAY_TICK_SECONDS)

    async def run_forever(self) -> None:
        self._running = True
        tasks: list[asyncio.Task] = []

        # Ghi trạng thái ban đầu cho TẤT CẢ connector ngay lúc khởi động → bảng
        # Connector Health có đủ hàng cố định, không chờ vòng poll đầu tiên. Nguồn
        # đã tắt (ENABLED=false) hiện rõ "đã tắt" thay vì trống/nhấp nháy.
        connector_status.report(
            "gdrive", False, "đang khởi động…", enabled=settings.gdrive_enabled
        )
        connector_status.report(
            "s3", False, "đang khởi động…", enabled=settings.s3_enabled
        )
        connector_status.report(
            "email", False, "đang khởi động…", enabled=settings.email_enabled
        )
        connector_status.report(
            "telegram",
            False,
            "đang khởi động…",
            enabled=settings.telegram_webhook_enabled,
        )

        if settings.gdrive_enabled:
            if settings.gdrive_webhook_enabled:
                effective_interval = settings.gdrive_poll_fallback_seconds
            else:
                effective_interval = (
                    settings.gdrive_sync_interval_seconds
                    or settings.gdrive_sync_interval_minutes * 60
                )
            tasks.append(
                asyncio.create_task(self._gdrive_sync_loop(), name="gdrive_sync")
            )
            logger.info(
                "Scheduler: bật gdrive-sync mỗi %ss (%s).",
                effective_interval,
                (
                    "lưới an toàn, webhook lo real-time"
                    if settings.gdrive_webhook_enabled
                    else "poll chính"
                ),
            )
        else:
            logger.info("Scheduler: GDRIVE_ENABLED=false → bỏ qua rclone sync loop.")

        if settings.eval_enabled:
            tasks.append(asyncio.create_task(self._eval_loop(), name="eval"))
            logger.info(
                "Scheduler: bật RAG Triad eval mỗi %ss.", settings.eval_interval_seconds
            )
        else:
            logger.info("Scheduler: EVAL_ENABLED=false → bỏ qua eval loop.")

        if settings.gdrive_enabled and settings.gdrive_webhook_enabled:
            tasks.append(
                asyncio.create_task(self._gdrive_watch_loop(), name="gdrive_watch")
            )
            logger.info(
                "Scheduler: bật GDrive push notification (real-time), gia hạn mỗi %sh.",
                settings.gdrive_channel_renew_hours,
            )
        elif settings.gdrive_webhook_enabled:
            logger.warning(
                "Scheduler: GDRIVE_WEBHOOK_ENABLED=true nhưng GDRIVE_ENABLED=false "
                "→ bỏ qua (bật GDRIVE_ENABLED trước)."
            )

        if settings.s3_enabled:
            tasks.append(asyncio.create_task(self._s3_watch_loop(), name="s3_watch"))
            logger.info(
                "Scheduler: bật S3 watch (SQS long-poll, real-time, KHÔNG polling "
                "định kỳ)."
            )
        else:
            logger.info("Scheduler: S3_ENABLED=false → bỏ qua S3 watch loop.")

        if settings.telegram_webhook_enabled:
            tasks.append(
                asyncio.create_task(self._telegram_watch_loop(), name="telegram_watch")
            )
            logger.info(
                "Scheduler: bật Telegram webhook (real-time, tái dùng tunnel Drive)."
            )
        else:
            logger.info(
                "Scheduler: TELEGRAM_WEBHOOK_ENABLED=false → bỏ qua Telegram watch "
                "loop."
            )

        if settings.email_enabled:
            tasks.append(
                asyncio.create_task(self._email_watch_loop(), name="email_watch")
            )
            logger.info(
                "Scheduler: bật Email watch (IMAP IDLE, real-time, KHÔNG cron/poll "
                "định kỳ)."
            )
        else:
            logger.info("Scheduler: EMAIL_ENABLED=false → bỏ qua Email watch loop.")

        if settings.dlq_replay_enabled:
            tasks.append(
                asyncio.create_task(self._dlq_replay_loop(), name="dlq_replay")
            )
            logger.info(
                "Scheduler: bật DLQ replay (3'/6'/12', tối đa 3 lần, chỉ cho lỗi "
                "Qdrant sập)."
            )
        else:
            logger.info(
                "Scheduler: DLQ_REPLAY_ENABLED=false → bỏ qua DLQ replay loop."
            )

        if not tasks:
            logger.warning("Scheduler: không có loop nào được bật, đứng chờ.")
        try:
            if tasks:
                # return_exceptions=True: lớp phòng thủ thứ 2 — nếu 1 loop lỡ
                # quên tự bọc try/except (như _gdrive_watch_loop/
                # _telegram_watch_loop TỪNG bị, xem fix pubsub reconnect ở
                # trên) thì lỗi CHỈ dừng đúng loop đó, KHÔNG lan sang các loop
                # độc lập khác (vd S3 không đụng Redis vẫn phải sống tiếp dù
                # gdrive pubsub chết). Không dùng return_exceptions=True thì
                # gather() raise ngay, rơi vào finally bên dưới → set
                # self._running=False → MỌI loop khác cũng bị cancel theo.
                results = await asyncio.gather(*tasks, return_exceptions=True)
                for task, result in zip(tasks, results):
                    if isinstance(result, BaseException) and not isinstance(
                        result, asyncio.CancelledError
                    ):
                        logger.error(
                            "Scheduler: loop '%s' dừng vì lỗi ngoài dự kiến: %s",
                            task.get_name(),
                            result,
                        )
            else:
                await self._idle()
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
