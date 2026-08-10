"""
File Watcher (Nửa A — phát hiện file, nhánh rclone + inotify)
============================================================
Theo dõi thư mục local ``WATCH_FOLDER`` bằng ``watchdog`` (inotify trên đĩa THẬT →
đáng tin, khác FUSE). Mỗi file được tạo/sửa/xóa → phát 1 ``FileIngestEvent`` vào
Kafka ``document-file-events``. ``scheduler`` chạy rclone sync định kỳ chính là "đồng
hồ" tạo file mới cho watcher này bắt.

Cơ chế chống trùng:
  - **Debounce**: gom nhiều event của cùng 1 path trong ``WATCH_DEBOUNCE_SECONDS`` rồi
    mới phát (rclone ghi partial / nhiều lần → chỉ bắn 1 event khi file "yên").
  - **Quét bù khi khởi động**: emit event cho mọi file có sẵn (idempotency dedup lo
    phần không đổi) để không bỏ sót file xuất hiện lúc watcher chưa chạy.
  - **Retry khi emit lỗi**: nếu Kafka tạm sập lúc phát (``_flush_due`` HOẶC
    ``_startup_rescan``), path được giữ lại (không drop) để tự thử lại sau
    ``_EMIT_RETRY_BACKOFF_SECONDS`` — tránh mất file "chui" khi Kafka chưa
    sẵn sàng đúng lúc watcher vừa khởi động hoặc đang flush.
"""

from __future__ import annotations

import asyncio
import logging
import signal
import time
from pathlib import Path

from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

from app.clients.kafka_client import kafka_producer
from app.clients.qdrant_client import make_doc_id
from app.core.config import settings
from app.schemas.streaming import ChangeType, FileIngestEvent
from app.services.reader_service import SUPPORTED_EXTENSIONS, FolderReader

logger = logging.getLogger(__name__)

# Khoảng chờ trước khi thử phát lại 1 path bị lỗi emit (Kafka tạm sập) — khớp
# quy ước backoff cố định của scheduler.py (5s/30s tùy loop).
_EMIT_RETRY_BACKOFF_SECONDS = 5.0


class _Handler(FileSystemEventHandler):
    """Chuyển callback watchdog (chạy ở thread Observer) về event loop qua
    ``call_soon_threadsafe`` để xử lý an toàn trong asyncio."""

    def __init__(self, on_event, loop: asyncio.AbstractEventLoop) -> None:
        self._on_event = on_event
        self._loop = loop

    def _dispatch(self, path: str, change_type: ChangeType) -> None:
        p = Path(path)
        if any(part.startswith(".") for part in p.parts):
            return  # bỏ qua file/thư mục ẩn (vd .dryrun_tmp, .gitkeep...)
        if p.suffix.lower() not in SUPPORTED_EXTENSIONS:
            return  # bỏ qua file tạm/không hỗ trợ (rclone .partial...)
        self._loop.call_soon_threadsafe(self._on_event, path, change_type)

    def on_created(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._dispatch(event.src_path, ChangeType.CREATED)

    def on_modified(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._dispatch(event.src_path, ChangeType.CREATED)

    def on_closed(self, event: FileSystemEvent) -> None:
        # inotify IN_CLOSE_WRITE — tín hiệu "file ghi xong" đáng tin nhất.
        if not event.is_directory:
            self._dispatch(event.src_path, ChangeType.CREATED)

    def on_moved(self, event: FileSystemEvent) -> None:
        # rclone ghi temp rồi rename → dest_path là file cuối cùng.
        if not event.is_directory:
            self._dispatch(event.src_path, ChangeType.REMOVED)
            self._dispatch(event.dest_path, ChangeType.CREATED)

    def on_deleted(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._dispatch(event.src_path, ChangeType.REMOVED)


class FileWatcher:
    def __init__(self) -> None:
        self.watch_folder = settings.watch_folder
        self.ingest_folder = Path(settings.ingest_folder)
        self.debounce = settings.watch_debounce_seconds
        self._running = False
        # path -> (change_type, deadline_monotonic)
        self._pending: dict[str, tuple[ChangeType, float]] = {}

    def _to_source(self, path: str) -> str:
        """Đường dẫn tuyệt đối → source TƯƠNG ĐỐI so với INGEST_FOLDER."""
        try:
            return str(Path(path).resolve().relative_to(self.ingest_folder.resolve()))
        except ValueError:
            return Path(path).name

    def _on_event(self, path: str, change_type: ChangeType) -> None:
        """Gọi trong event loop (đã threadsafe). Debounce: dời hạn phát của path."""
        self._pending[path] = (change_type, time.monotonic() + self.debounce)

    async def _emit(self, source: str, change_type: ChangeType) -> None:
        event = FileIngestEvent(
            doc_id=make_doc_id(source),
            source_path=source,
            change_type=change_type,
            job_id=None,  # event streaming rời, không thuộc batch job nào
        )
        await kafka_producer.send_event(
            topic=settings.kafka_topic_file_events,
            value=event.to_kafka_value(),
            key=event.doc_id,
        )
        logger.info("Watcher phát event [%s] %s", change_type.value, source)

    def _retry_later(self, abs_path: str, change_type: ChangeType) -> None:
        """Xếp lại path vào hàng đợi debounce để _flush_due tự thử lần sau."""
        self._pending[abs_path] = (
            change_type,
            time.monotonic() + _EMIT_RETRY_BACKOFF_SECONDS,
        )

    async def _flush_due(self) -> None:
        now = time.monotonic()
        due = [(p, ct) for p, (ct, dl) in self._pending.items() if dl <= now]
        for path, change_type in due:
            try:
                await self._emit(self._to_source(path), change_type)
            except Exception as exc:  # noqa: BLE001 - Kafka tạm lỗi
                logger.error(
                    "Không phát được event cho '%s': %s — sẽ thử lại sau %.0fs.",
                    path,
                    exc,
                    _EMIT_RETRY_BACKOFF_SECONDS,
                )
                # Pop CHỈ khi emit thành công (xem bên dưới) — lỗi thì dời deadline
                # ra thay vì xóa khỏi _pending, để lần flush kế tiếp tự thử lại
                # đúng path này. Trước đây pop chạy TRƯỚC try/emit → Kafka sập lúc
                # flush là mất luôn, không gì giữ lại để thử nữa.
                self._retry_later(path, change_type)
                continue
            self._pending.pop(path, None)

    async def _startup_rescan(self) -> None:
        """Quét bù: emit CREATED cho mọi file có sẵn (dedup lo phần không đổi)."""
        sources = FolderReader(str(self.ingest_folder)).list_sources()
        logger.info("Watcher quét bù %d file có sẵn lúc khởi động.", len(sources))
        for source in sources:
            try:
                await self._emit(source, ChangeType.CREATED)
            except Exception as exc:  # noqa: BLE001
                # Kafka chưa sẵn sàng lúc watcher khởi động là tình huống RẤT hay
                # gặp (2 container start gần nhau) -> phải giữ lại, nếu không toàn
                # bộ file có sẵn biến mất khỏi pipeline (_flush_due chỉ chạy sau
                # rescan, và rescan vốn không tự retry).
                logger.error("Quét bù '%s' lỗi: %s — sẽ thử lại.", source, exc)
                self._retry_later(str(self.ingest_folder / source), ChangeType.CREATED)

    async def run_forever(self) -> None:
        self._running = True
        loop = asyncio.get_running_loop()
        await self._startup_rescan()

        handler = _Handler(self._on_event, loop)
        observer = Observer()
        observer.schedule(handler, self.watch_folder, recursive=True)
        observer.start()
        logger.info(
            "FileWatcher theo dõi '%s' (debounce=%.1fs)",
            self.watch_folder,
            self.debounce,
        )
        # Local Inbox = watcher đang chạy. Báo ngay cho dashboard (Connector
        # Health) + heartbeat định kỳ để có mốc "hoạt động gần nhất".
        from app.services import connector_status

        connector_status.report("inbox", True, f"đang theo dõi {self.watch_folder}")

        try:
            beats = 0
            while self._running:
                await self._flush_due()
                await asyncio.sleep(0.5)
                beats += 1
                if beats % 60 == 0:  # ~30s: cập nhật timestamp heartbeat
                    connector_status.report(
                        "inbox", True, f"đang theo dõi {self.watch_folder}"
                    )
        except asyncio.CancelledError:
            logger.info("FileWatcher nhận tín hiệu hủy.")
        finally:
            observer.stop()
            observer.join(timeout=5)
            await kafka_producer.stop()

    def stop(self) -> None:
        self._running = False


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    watcher = FileWatcher()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, watcher.stop)
    logger.info("Đang khởi chạy FileWatcher process...")
    await watcher.run_forever()


if __name__ == "__main__":
    asyncio.run(main())
