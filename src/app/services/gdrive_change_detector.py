"""
Google Drive Change Detector (Ephemeral streaming — thay rclone sync mirror)
============================================================================
Thay vì ``rclone sync`` (mirror TOÀN BỘ folder về đĩa → tràn dung lượng với corpus
lớn), detector này chỉ:

  1. ``rclone lsjson`` — lấy **metadata** (path, size, modtime, md5) của folder,
     KHÔNG tải nội dung.
  2. So (diff) với state đã thấy lần trước lưu ở Redis hash ``gdrive:seen``
     (``rel_path -> change_key``) → tính file mới/đổi (CREATED) và file mất (REMOVED).
  3. **Emit-then-mark**: phát ``FileIngestEvent`` (kèm ``remote_ref`` để worker
     tải-tạm) vào Kafka TRƯỚC (send_and_wait = ack bền), rồi mới ghi state Redis. Nếu
     crash giữa chừng → state chưa cập nhật → vòng poll sau re-emit → idempotency ở
     worker lo phần trùng. Không mất file.

Worker (``ingest_worker``) mới là bên tải bytes: ``rclone copyto <remote_ref> <temp>``
→ chunk → embed → xóa temp. Nhờ vậy đĩa đỉnh ≈ (concurrency × file lớn nhất).
"""

from __future__ import annotations

import json
import logging
import subprocess
import time
from typing import NamedTuple

from app.clients.kafka_client import kafka_producer
from app.clients.qdrant_client import QdrantClient, make_doc_id
from app.core.config import settings
from app.core.job_store import get_redis_client, job_store
from app.schemas.streaming import ChangeType, FileIngestEvent
from app.services.reader_service import SUPPORTED_EXTENSIONS

logger = logging.getLogger(__name__)

# Cùng bộ cờ export như GoogleDriveSyncService để Google-native docs (Docs/Sheets)
# hiện ra dưới dạng file nhị phân tải được. File nhị phân thường (pdf...) bỏ qua cờ này.
_EXPORT_FORMATS = "pdf,docx,xlsx,csv"

# Lưới an toàn cho cờ in_flight khi worker chết trước lúc gỡ cờ (bình thường
# ingest_worker gỡ trong finally). Trong khoảng TTL này mọi thay đổi của file bị
# vòng poll bỏ qua → giữ ngắn.
_IN_FLIGHT_TTL_SECONDS = 600


class _Change(NamedTuple):
    rel_path: str  # đường dẫn tương đối trong folder Drive, vd "sub/a.pdf"
    change_key: str  # md5 nếu có, else "modtime|size" — dùng để phát hiện thay đổi


class GDriveChangeDetector:
    """Phát hiện thay đổi trên Drive bằng lsjson-diff và phát event tham chiếu."""

    def __init__(self, folder_id: str | None = None, remote: str = "gdrive") -> None:
        self.folder_id = folder_id or settings.gdrive_folder_id
        self.remote = remote  # tên remote trong rclone.conf
        self.redis = get_redis_client()
        self.seen_key = "gdrive:seen"
        self.qdrant = QdrantClient()

    # ── Detection (blocking; gọi qua asyncio.to_thread từ scheduler) ──────────────
    def _list_remote(self) -> dict[str, str]:
        """Chạy ``rclone lsjson`` → {rel_path: change_key} cho file được hỗ trợ."""
        cmd = [
            "rclone",
            "lsjson",
            f"{self.remote}:",
            "-R",  # đệ quy
            "--drive-root-folder-id",
            self.folder_id,
            "--drive-export-formats",
            _EXPORT_FORMATS,
            "--files-only",
            "--hash",  # điền Hashes.md5 (Drive trả md5Checksum sẵn → KHÔNG tải file)
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, check=True)
        entries = json.loads(result.stdout or "[]")

        current: dict[str, str] = {}
        for e in entries:
            if e.get("IsDir"):
                continue
            rel_path = e.get("Path", "")
            if not rel_path:
                continue
            # Lọc theo đuôi được hỗ trợ (giống reader_service).
            dot = rel_path.rfind(".")
            suffix = rel_path[dot:].lower() if dot != -1 else ""
            if suffix not in SUPPORTED_EXTENSIONS:
                continue
            md5 = (e.get("Hashes") or {}).get("md5") or ""
            # Google-native docs không có md5 → dùng modtime + size làm khóa thay đổi.
            change_key = md5 or f"{e.get('ModTime', '')}|{e.get('Size', '')}"
            current[rel_path] = change_key
        return current

    def compute_changes(self) -> tuple[list[_Change], list[str]]:
        """Trả (changed, removed_rel_paths) bằng cách
        diff remote vs state Redis & Qdrant.
        """
        if not self.folder_id:
            logger.error("GDRIVE_FOLDER_ID chưa cấu hình → bỏ qua detect.")
            return [], []

        current = self._list_remote()
        seen_raw = self.redis.hgetall(self.seen_key)
        seen = {
            (k.decode("utf-8") if isinstance(k, bytes) else k): (
                v.decode("utf-8") if isinstance(v, bytes) else v
            )
            for k, v in seen_raw.items()
        }

        # Lấy danh sách các source_file hiện có trong Qdrant (self-healing)
        indexed_sources: set[str] = set()
        qdrant_ok = False
        try:
            indexed_sources = self.qdrant.get_all_sources(prefix="gdrive/")
            qdrant_ok = True
        except Exception as exc:
            logger.warning("Lỗi lấy danh sách sources từ Qdrant: %s", exc)

        has_running = job_store.has_running_jobs(prefix="gdrive-sync-")

        changed: list[_Change] = []
        for rel, key in current.items():
            source_path = self._source_path(rel)
            # Kiểm tra cờ in_flight: nếu đang được worker xử lý thì bỏ qua
            if self.redis.exists(f"gdrive:in_flight:{rel}"):
                logger.debug("Bỏ qua '%s' vì đang trong trạng thái in_flight", rel)
                continue

            if seen.get(rel) != key:
                # File mới hoặc đổi MD5 hash -> luôn thêm vào changed
                changed.append(_Change(rel, key))
            elif not has_running and qdrant_ok and source_path not in indexed_sources:
                # Self-healing: không kích hoạt khi có job chạy.
                # Kích hoạt khi qdrant_ok=True và file vắng
                # trong Qdrant (kể cả khi indexed_sources rỗng).
                changed.append(_Change(rel, key))

        # File bị xóa trên Drive HOẶC vector mồ côi trong Qdrant
        removed_set = {rel for rel in seen if rel not in current}
        if qdrant_ok:
            for src in indexed_sources:
                if src.startswith("gdrive/"):
                    rel = src[len("gdrive/") :]
                    # Vector mồ côi: không có trên Drive và KHÔNG phải đang in_flight
                    if rel not in current and not self.redis.exists(
                        f"gdrive:in_flight:{rel}"
                    ):
                        removed_set.add(rel)

        return changed, list(removed_set)

    def reset_seen_state(self) -> int:
        """Xóa toàn bộ state tracking trong Redis (gdrive:seen & gdrive:in_flight:*).
        Dùng khi reindex hoặc buộc sync lại từ đầu."""
        deleted = 0
        try:
            if self.redis.exists(self.seen_key):
                self.redis.delete(self.seen_key)
                deleted += 1
            for key in self.redis.scan_iter("gdrive:in_flight:*"):
                self.redis.delete(key)
                deleted += 1
            logger.info("Đã xóa Redis state tracking của GDrive (count=%d).", deleted)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Lỗi khi reset Redis state GDrive: %s", exc)
        return deleted

    # ── Emit-then-mark (async; gọi từ scheduler loop) ─────────────────────────────
    def _source_path(self, rel_path: str) -> str:
        """Khóa logic trong Qdrant, gắn tiền tố 'gdrive/' (khớp namespace cũ)."""
        return f"gdrive/{rel_path}"

    async def emit_changed(self, change: _Change, job_id: str | None = None) -> None:
        source = self._source_path(change.rel_path)
        event = FileIngestEvent(
            doc_id=make_doc_id(source),
            source_path=source,
            change_type=ChangeType.CREATED,
            remote_ref=f"{self.remote}:{change.rel_path}",
            job_id=job_id,
            connector="gdrive",
        )
        await kafka_producer.send_event(
            topic=settings.kafka_topic_file_events,
            value=event.to_kafka_value(),
            key=event.doc_id,
        )
        # Chỉ ghi state SAU KHI event đã ack bền (emit-then-mark).
        self.redis.hset(self.seen_key, change.rel_path, change.change_key)
        # Đánh dấu cờ in-flight. TTL là lưới an toàn cho trường hợp worker chết
        # trước khi kịp gỡ cờ — trong khoảng đó mọi thay đổi của file bị vòng poll
        # bỏ qua, nên giữ ngắn (10 phút, thừa cho file lớn nhất) thay vì 1 giờ.
        self.redis.setex(
            f"gdrive:in_flight:{change.rel_path}", _IN_FLIGHT_TTL_SECONDS, str(time.time())
        )
        if job_id:
            job_store.set_file_status(job_id, change.rel_path, "queued")
        logger.info("Detector phát CREATED %s [set in_flight]", source)

    async def emit_removed(self, rel_path: str, job_id: str | None = None) -> None:
        source = self._source_path(rel_path)
        event = FileIngestEvent(
            doc_id=make_doc_id(source),
            source_path=source,
            change_type=ChangeType.REMOVED,
            job_id=job_id,
            connector="gdrive",
        )
        await kafka_producer.send_event(
            topic=settings.kafka_topic_file_events,
            value=event.to_kafka_value(),
            key=event.doc_id,
        )
        self.redis.hdel(self.seen_key, rel_path)
        if job_id:
            job_store.set_file_status(job_id, rel_path, "queued")
        logger.info("Detector phát REMOVED %s", source)
