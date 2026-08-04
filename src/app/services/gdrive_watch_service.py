"""
Google Drive Watch Service (Push Notifications — real-time, thay poll)
=======================================================================
Đăng ký kênh ``changes.watch()`` với Drive API để Google TỰ GỌI webhook của ta mỗi
khi có file tạo/sửa/xóa trong phạm vi Service Account thấy được — near-real-time
(độ trễ thường vài giây), khác hẳn ``GDriveChangeDetector`` (poll định kỳ bằng
``rclone lsjson``).

Thiết kế: KHÔNG viết lại state machine an toàn (emit-then-mark, in_flight, self-
healing) — ``GDriveWatchService`` chỉ lo phần "phát hiện nhanh hơn" rồi **giao lại**
cho ``GDriveChangeDetector.emit_changed/emit_removed`` xử lý, dùng chung 1 state
Redis (``gdrive:seen``). Nhờ vậy push và poll (lưới an toàn chậm hơn, phòng khi
webhook bị lỡ) không bao giờ đá nhau.

Giới hạn đã biết (chấp nhận được cho quy mô đồ án):
  - Drive Changes API trả về thay đổi trên TOÀN BỘ corpus Service Account thấy
    được, không lọc sẵn theo folder → phải tự lọc bằng ``folder_index`` (map
    folder_id → rel_path, xây bằng cách duyệt đệ quy 1 lần, refresh mỗi lần gia
    hạn kênh). Nếu 1 file mới được tạo TRONG 1 subfolder MỚI (cả hai cùng lúc),
    khoảnh khắc đó fallback poll (lsjson, tự nhiên đệ quy) sẽ bắt bù ở chu kỳ sau.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from pathlib import Path

from google.oauth2 import service_account
from googleapiclient.discovery import build

from app.core.config import settings
from app.core.job_store import get_redis_client
from app.services.gdrive_change_detector import GDriveChangeDetector, _Change

logger = logging.getLogger(__name__)

_PAGE_TOKEN_KEY = "gdrive:watch:page_token"
_CHANNEL_KEY = "gdrive:watch:channel"  # hash: id, resource_id, token, expiration
_FOLDER_INDEX_KEY = "gdrive:watch:folder_index"  # hash: folder_id -> rel_path

# changes.watch()/changes.list() là REST API thật của Drive — rclone KHÔNG hỗ trợ
# webhook nên không thể tái dùng đường credentials của GoogleDriveSyncService (đã
# refactor sang gọi rclone subprocess thuần, không còn service_account Python nữa).
# Module này tự nạp credentials riêng, độc lập.
_SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]


class GDriveWatchService:
    """Quản lý vòng đời kênh push notification + xử lý thông báo đến."""

    def __init__(self, folder_id: str | None = None) -> None:
        self.folder_id = folder_id or settings.gdrive_folder_id
        self.redis = get_redis_client()
        self.detector = GDriveChangeDetector(folder_id=self.folder_id)
        self._creds = self._load_credentials()
        self.service = (
            build("drive", "v3", credentials=self._creds) if self._creds else None
        )

    def _load_credentials(self) -> service_account.Credentials | None:
        """Nạp Service Account credentials trực tiếp (KHÔNG qua rclone — changes.watch
        là REST API, rclone không hỗ trợ webhook). Ưu tiên file JSON, fallback biến
        môi trường ``GDRIVE_SERVICE_ACCOUNT_JSON``."""
        key_path = Path(settings.gdrive_credentials_path)
        if not key_path.is_absolute():
            project_root = (
                Path("/app") if Path("/app").exists() else Path(__file__).parents[3]
            )
            key_path = project_root / settings.gdrive_credentials_path

        if key_path.exists():
            if not key_path.is_file():
                # Docker tự tạo thư mục rỗng khi bind-mount 1 file không tồn tại
                # trên host — dấu hiệu credentials THẬT chưa từng được đặt vào.
                logger.error(
                    "GDriveWatch: '%s' là THƯ MỤC, không phải file JSON — có thể "
                    "Docker tự tạo do bind-mount file chưa tồn tại trên host. "
                    "Đặt file Service Account JSON thật vào đúng đường dẫn này.",
                    key_path,
                )
                return None
            try:
                return service_account.Credentials.from_service_account_file(
                    str(key_path), scopes=_SCOPES
                )
            except Exception:
                logger.exception(
                    "GDriveWatch: đọc credentials từ file '%s' thất bại.", key_path
                )
                return None

        if settings.gdrive_service_account_json:
            try:
                info = json.loads(settings.gdrive_service_account_json)
                return service_account.Credentials.from_service_account_info(
                    info, scopes=_SCOPES
                )
            except Exception:
                logger.exception(
                    "GDriveWatch: GDRIVE_SERVICE_ACCOUNT_JSON không hợp lệ."
                )
                return None

        logger.warning(
            "GDriveWatch: không tìm thấy credentials (file '%s' hoặc biến env).",
            key_path,
        )
        return None

    # ── Folder index (lọc change thuộc phạm vi folder ta theo dõi) ─────────────

    def _build_folder_index(self) -> dict[str, str]:
        """Duyệt đệ quy toàn bộ subfolder dưới ``folder_id`` → {folder_id: rel_path}.
        Gốc tự ánh xạ về ``""``."""
        index: dict[str, str] = {self.folder_id: ""}
        if not self.service:
            return index

        def _walk(parent_id: str, parent_rel: str) -> None:
            query = (
                f"'{parent_id}' in parents and "
                "mimeType = 'application/vnd.google-apps.folder' and trashed = false"
            )
            page_token = None
            while True:
                resp = (
                    self.service.files()
                    .list(
                        q=query,
                        spaces="drive",
                        fields="nextPageToken, files(id, name)",
                        pageToken=page_token,
                    )
                    .execute()
                )
                for f in resp.get("files", []):
                    rel = f"{parent_rel}/{f['name']}" if parent_rel else f["name"]
                    index[f["id"]] = rel
                    _walk(f["id"], rel)
                page_token = resp.get("nextPageToken")
                if not page_token:
                    break

        _walk(self.folder_id, "")
        return index

    def _refresh_folder_index(self) -> dict[str, str]:
        index = self._build_folder_index()
        if index:
            self.redis.delete(_FOLDER_INDEX_KEY)
            self.redis.hset(_FOLDER_INDEX_KEY, mapping=index)
        logger.info("GDriveWatch: folder_index refresh (%d folder).", len(index))
        return index

    def _load_folder_index(self) -> dict[str, str]:
        raw = self.redis.hgetall(_FOLDER_INDEX_KEY)
        if not raw:
            return self._refresh_folder_index()
        return {
            (k.decode() if isinstance(k, bytes) else k): (
                v.decode() if isinstance(v, bytes) else v
            )
            for k, v in raw.items()
        }

    def _resolve_rel_path(self, file: dict, folder_index: dict[str, str]) -> str | None:
        """Trả rel_path (vd "sub/a.pdf") nếu thuộc phạm vi theo dõi, else None."""
        parents = file.get("parents") or []
        for pid in parents:
            if pid in folder_index:
                parent_rel = folder_index[pid]
                name = file.get("name", "")
                return f"{parent_rel}/{name}" if parent_rel else name
        return None

    # ── Channel lifecycle ────────────────────────────────────────────────────

    def _resolve_base_url(self) -> str:
        """Ưu tiên URL do ``tunnel_registrar`` tự dò ghi vào Redis (quick tunnel,
        đổi mỗi lần restart) — fallback ``GDRIVE_WEBHOOK_BASE_URL`` trong .env (hợp
        khi dùng named tunnel/domain cố định, không cần registrar)."""
        raw = self.redis.get("gdrive:watch:base_url")
        dynamic = raw.decode() if isinstance(raw, bytes) else raw
        return dynamic or settings.gdrive_webhook_base_url

    def register_channel(self) -> bool:
        """Đăng ký kênh ``changes.watch()`` mới. Trả False nếu thiếu điều kiện
        (credentials/base_url) — log rõ lý do, KHÔNG raise (best-effort)."""
        if not self.service:
            logger.error("GDriveWatch: thiếu credentials, không đăng ký được kênh.")
            return False
        base_url = self._resolve_base_url()
        if not base_url:
            logger.error(
                "GDriveWatch: chưa có URL webhook (Redis/ENV trống) — "
                "chờ tunnel_registrar dò URL."
            )
            return False

        try:
            start_token = (
                self.service.changes()
                .getStartPageToken(supportsAllDrives=True)
                .execute()["startPageToken"]
            )
            self.redis.set(_PAGE_TOKEN_KEY, start_token)

            channel_id = str(uuid.uuid4())
            token = settings.gdrive_webhook_token or str(uuid.uuid4())
            address = f"{base_url.rstrip('/')}/webhooks/gdrive"
            # Xin Google 1 mốc hết hạn dài hơn mặc định (không set field này thì
            # Google tự áp ~1h) — best-effort, Google có thể vẫn tự cap thấp hơn.
            # Chỗ dựa CHÍNH của việc không bị "kênh chết mà không ai biết" là
            # scheduler đọc lại `expiration` THẬT (xem get_channel_expiration_ms())
            # để tính lại chu kỳ gia hạn, không phải giá trị xin ở đây.
            requested_expiration_ms = int(time.time() * 1000) + 24 * 3600 * 1000

            body = {
                "id": channel_id,
                "type": "web_hook",
                "address": address,
                "token": token,
                # Drive API strict-type field int64 → PHẢI là string chứa số
                # nguyên, không phải int thô (dễ bị API từ chối/âm thầm bỏ qua).
                "expiration": str(requested_expiration_ms),
            }
            resp = (
                self.service.changes()
                .watch(
                    pageToken=start_token,
                    body=body,
                    supportsAllDrives=True,
                    includeItemsFromAllDrives=True,
                )
                .execute()
            )
            self.redis.hset(
                _CHANNEL_KEY,
                mapping={
                    "id": channel_id,
                    "resource_id": resp.get("resourceId", ""),
                    "token": token,
                    "expiration": resp.get("expiration", ""),
                },
            )
            self._refresh_folder_index()
            logger.info(
                "GDriveWatch: đăng ký kênh OK [channel=%s, address=%s, expiration=%s]",
                channel_id,
                address,
                resp.get("expiration"),
            )
            return True
        except Exception:
            logger.exception("GDriveWatch: đăng ký kênh thất bại.")
            return False

    def stop_channel(self) -> None:
        """Hủy kênh hiện tại (best-effort, dùng khi renew để tránh rác kênh cũ)."""
        if not self.service:
            return
        raw = self.redis.hgetall(_CHANNEL_KEY)
        if not raw:
            return
        info = {
            (k.decode() if isinstance(k, bytes) else k): (
                v.decode() if isinstance(v, bytes) else v
            )
            for k, v in raw.items()
        }
        if not info.get("id") or not info.get("resource_id"):
            return
        try:
            self.service.channels().stop(
                body={"id": info["id"], "resourceId": info["resource_id"]}
            ).execute()
            logger.info("GDriveWatch: đã hủy kênh cũ [channel=%s]", info["id"])
        except Exception as exc:  # noqa: BLE001 - kênh có thể đã hết hạn tự nhiên
            logger.warning("GDriveWatch: hủy kênh cũ lỗi (bỏ qua): %s", exc)
        finally:
            self.redis.delete(_CHANNEL_KEY)

    def renew_channel(self) -> bool:
        """Hủy kênh cũ (nếu có) rồi đăng ký kênh mới. Gọi định kỳ trước khi hết hạn."""
        self.stop_channel()
        return self.register_channel()

    def get_channel_expiration_ms(self) -> int | None:
        """Đọc lại `expiration` (epoch ms) Google THẬT SỰ cấp cho kênh hiện tại
        (đã lưu vào Redis lúc `register_channel()` thành công, dòng ~236-247).

        Dùng để scheduler tự tính lại chu kỳ gia hạn theo giá trị THẬT thay vì
        đoán/hardcode — Google có thể cấp ngắn hơn nhiều so với mốc đã xin
        (mặc định ~1h nếu không xin, và dù có xin vẫn có thể bị cap). Trả
        `None` nếu chưa từng đăng ký kênh hoặc giá trị lưu bị hỏng/rỗng —
        KHÔNG raise, để caller tự fallback an toàn."""
        raw = self.redis.hget(_CHANNEL_KEY, "expiration")
        if raw is None:
            return None
        raw = raw.decode() if isinstance(raw, bytes) else raw
        try:
            return int(raw)
        except (TypeError, ValueError):
            return None

    def verify_token(self, token: str) -> bool:
        """Kiểm tra token trong header ``X-Goog-Channel-Token`` khớp kênh đã đăng ký."""
        stored = self.redis.hget(_CHANNEL_KEY, "token")
        if stored is None:
            return False
        stored = stored.decode() if isinstance(stored, bytes) else stored
        return stored == token

    # ── Xử lý thông báo đến (gọi từ route webhook) ──────────────────────────────

    async def process_notification(self) -> dict[str, int]:
        """Gọi ``changes.list()`` từ page_token đã lưu, lọc theo phạm vi folder,
        emit event qua ``GDriveChangeDetector`` (dùng chung state 'gdrive:seen').
        Trả {"changed": n, "removed": n} để log/quan sát."""
        if not self.service:
            logger.error("GDriveWatch: thiếu credentials, bỏ qua notification.")
            return {"changed": 0, "removed": 0}

        page_token = self.redis.get(_PAGE_TOKEN_KEY)
        if page_token is None:
            # Chưa từng đăng ký (hoặc mất state) → không biết bắt đầu từ đâu.
            logger.warning("GDriveWatch: thiếu page_token, bỏ qua (chờ renew kế tiếp).")
            return {"changed": 0, "removed": 0}
        page_token = (
            page_token.decode() if isinstance(page_token, bytes) else page_token
        )

        folder_index = self._load_folder_index()
        changed_count = 0
        removed_count = 0

        while page_token:
            resp = (
                self.service.changes()
                .list(
                    pageToken=page_token,
                    spaces="drive",
                    supportsAllDrives=True,
                    includeItemsFromAllDrives=True,
                    fields=(
                        "nextPageToken, newStartPageToken, "
                        "changes(fileId, removed, file(id, name, parents, trashed, "
                        "mimeType, md5Checksum, modifiedTime, size))"
                    ),
                )
                .execute()
            )

            for change in resp.get("changes", []):
                file = change.get("file") or {}
                is_removed = change.get("removed", False) or file.get("trashed", False)

                if file.get("mimeType") == "application/vnd.google-apps.folder":
                    # Folder mới xuất hiện trong phạm vi ta theo dõi → cập nhật index
                    # ngay để các file con (có thể tới trong CÙNG batch) lọc đúng.
                    if not is_removed:
                        rel = self._resolve_rel_path(file, folder_index)
                        if rel is not None:
                            folder_index[file["id"]] = rel
                            self.redis.hset(_FOLDER_INDEX_KEY, file["id"], rel)
                    continue

                rel_path = self._resolve_rel_path(file, folder_index)
                if rel_path is None:
                    continue  # Ngoài phạm vi folder ta theo dõi.

                # Dedup theo CHÍNH state 'gdrive:seen' mà compute_changes() (nhánh
                # poll) đã dùng — BẮT BUỘC phải có ở đây. Google Changes API phát
                # NHIỀU change token riêng biệt cho CÙNG 1 file trong lúc xử lý 1
                # lần upload (thumbnail, virus scan, search index...), dù nội dung
                # không hề đổi — đã quan sát thực tế 6 webhook trong 25 giây cho 1
                # file. Không dedupe ở đây → emit_changed() vô điều kiện mỗi lần →
                # Kafka → worker xử lý lại → log lặp "Processing"/"Skipped" liên
                # tục, dù VĐ1 (self-heal ở nhánh poll) đã được vá — đây là đường
                # HOÀN TOÀN khác, self-heal không chạm tới được.
                seen_raw = self.redis.hget(self.detector.seen_key, rel_path)
                seen_val = (
                    seen_raw.decode() if isinstance(seen_raw, bytes) else seen_raw
                )

                if is_removed:
                    if seen_val is None:
                        # Chưa từng track file này (hoặc đã xử lý removal rồi) —
                        # khớp đúng ngữ nghĩa removed_set của compute_changes(),
                        # vốn chỉ coi là 'removed' nếu trước đó có trong 'seen'.
                        continue
                    await self.detector.emit_removed(rel_path)
                    removed_count += 1
                else:
                    md5 = file.get("md5Checksum") or ""
                    change_key = md5 or (
                        f"{file.get('modifiedTime', '')}|{file.get('size', '')}"
                    )
                    if seen_val == change_key:
                        continue  # Nội dung KHÔNG đổi — notification thừa, bỏ qua.
                    await self.detector.emit_changed(_Change(rel_path, change_key))
                    changed_count += 1

            page_token = resp.get("nextPageToken")
            new_start = resp.get("newStartPageToken")
            if new_start:
                self.redis.set(_PAGE_TOKEN_KEY, new_start)

        logger.info(
            "GDriveWatch: xử lý notification xong (changed=%d, removed=%d).",
            changed_count,
            removed_count,
        )
        return {"changed": changed_count, "removed": removed_count}
