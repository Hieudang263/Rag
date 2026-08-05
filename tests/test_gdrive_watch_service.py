"""
Unit tests cho GDriveWatchService: vòng đời kênh push notification (register/stop/
renew), lọc phạm vi folder (folder_index), và xử lý notification (changes.list diff
→ emit qua GDriveChangeDetector).
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.gdrive_change_detector import _Change
from app.services.gdrive_watch_service import GDriveWatchService


def _make_service(mocker, credentials_ok: bool = True) -> GDriveWatchService:
    mocker.patch("app.services.gdrive_watch_service.get_redis_client")
    mocker.patch(
        "app.services.gdrive_watch_service.GDriveChangeDetector",
        return_value=MagicMock(),
    )
    fake_creds = MagicMock() if credentials_ok else None
    mocker.patch.object(
        GDriveWatchService, "_load_credentials", return_value=fake_creds
    )
    if credentials_ok:
        mocker.patch(
            "app.services.gdrive_watch_service.build", return_value=MagicMock()
        )
    watch = GDriveWatchService(folder_id="root123")
    watch.detector.emit_changed = AsyncMock()
    watch.detector.emit_removed = AsyncMock()
    return watch


# ── register_channel ─────────────────────────────────────────────────────────


def test_register_channel_fails_without_credentials(mocker):
    watch = _make_service(mocker, credentials_ok=False)
    assert watch.register_channel() is False


def test_register_channel_fails_without_base_url(mocker):
    watch = _make_service(mocker)
    watch.redis.get.return_value = None  # Redis lẫn settings đều trống
    with patch("app.services.gdrive_watch_service.settings") as mock_settings:
        mock_settings.gdrive_webhook_base_url = ""
        assert watch.register_channel() is False


def test_register_channel_success(mocker):
    watch = _make_service(mocker)
    watch.redis.get.return_value = None  # → fallback settings.gdrive_webhook_base_url
    watch.service.changes().getStartPageToken().execute.return_value = {
        "startPageToken": "tok1"
    }
    watch.service.changes().watch().execute.return_value = {
        "resourceId": "rid1",
        "expiration": "999999",
    }
    mocker.patch.object(watch, "_refresh_folder_index", return_value={"root123": ""})

    with patch("app.services.gdrive_watch_service.settings") as mock_settings:
        mock_settings.gdrive_webhook_base_url = "https://tunnel.example.com"
        mock_settings.gdrive_webhook_token = "fixed-token"
        ok = watch.register_channel()

    assert ok is True
    watch.redis.set.assert_any_call("gdrive:watch:page_token", "tok1")
    hset_call = watch.redis.hset.call_args
    assert hset_call.kwargs["mapping"]["resource_id"] == "rid1"
    assert hset_call.kwargs["mapping"]["token"] == "fixed-token"


def test_register_channel_requests_expiration_as_string(mocker):
    """Bug đã fix: kênh không xin expiration → Google tự áp mặc định ~1h, nhưng
    scheduler chỉ gia hạn lại sau 12h → webhook chết âm thầm 11h/chu kỳ. Giờ
    phải xin 1 mốc dài hơn, và Drive API strict-type int64 nên PHẢI là string
    số nguyên — không chỉ assert có key (sẽ Pass nhầm dù để int thô)."""
    watch = _make_service(mocker)
    watch.redis.get.return_value = None
    watch.service.changes().getStartPageToken().execute.return_value = {
        "startPageToken": "tok1"
    }
    watch.service.changes().watch().execute.return_value = {
        "resourceId": "rid1",
        "expiration": "999999",
    }
    mocker.patch.object(watch, "_refresh_folder_index", return_value={"root123": ""})

    with patch("app.services.gdrive_watch_service.settings") as mock_settings:
        mock_settings.gdrive_webhook_base_url = "https://tunnel.example.com"
        mock_settings.gdrive_webhook_token = "fixed-token"
        assert watch.register_channel() is True

    watch_call = watch.service.changes().watch.call_args
    body_sent = watch_call.kwargs["body"]
    assert "expiration" in body_sent
    assert (
        isinstance(body_sent["expiration"], str) and body_sent["expiration"].isdigit()
    )


def test_register_channel_prefers_redis_url_over_env(mocker):
    """tunnel_registrar ghi URL vào Redis → ưu tiên URL đó hơn .env tĩnh."""
    watch = _make_service(mocker)
    watch.redis.get.return_value = b"https://from-redis.trycloudflare.com"
    watch.service.changes().getStartPageToken().execute.return_value = {
        "startPageToken": "tok1"
    }
    watch.service.changes().watch().execute.return_value = {
        "resourceId": "rid1",
        "expiration": "999999",
    }
    mocker.patch.object(watch, "_refresh_folder_index", return_value={"root123": ""})

    with patch("app.services.gdrive_watch_service.settings") as mock_settings:
        mock_settings.gdrive_webhook_base_url = "https://static-env-url.example.com"
        mock_settings.gdrive_webhook_token = "fixed-token"
        assert watch.register_channel() is True

    watch_call = watch.service.changes().watch.call_args
    assert (
        watch_call.kwargs["body"]["address"]
        == "https://from-redis.trycloudflare.com/webhooks/gdrive"
    )


def test_register_channel_api_error_returns_false(mocker):
    watch = _make_service(mocker)
    watch.redis.get.return_value = None
    watch.service.changes().getStartPageToken().execute.side_effect = RuntimeError(
        "boom"
    )
    with patch("app.services.gdrive_watch_service.settings") as mock_settings:
        mock_settings.gdrive_webhook_base_url = "https://tunnel.example.com"
        assert watch.register_channel() is False


# ── stop_channel / renew_channel ─────────────────────────────────────────────


def test_stop_channel_noop_when_nothing_registered(mocker):
    watch = _make_service(mocker)
    watch.redis.hgetall.return_value = {}
    watch.stop_channel()
    watch.service.channels().stop.assert_not_called()


def test_stop_channel_calls_drive_api(mocker):
    watch = _make_service(mocker)
    watch.redis.hgetall.return_value = {
        b"id": b"chan1",
        b"resource_id": b"res1",
        b"token": b"tok",
    }
    watch.stop_channel()
    watch.service.channels().stop.assert_called_once()
    watch.redis.delete.assert_called_once_with("gdrive:watch:channel")


def test_renew_channel_stops_then_registers(mocker):
    watch = _make_service(mocker)
    mocker.patch.object(watch, "stop_channel")
    mocker.patch.object(watch, "register_channel", return_value=True)
    assert watch.renew_channel() is True
    watch.stop_channel.assert_called_once()
    watch.register_channel.assert_called_once()


# ── get_channel_expiration_ms ────────────────────────────────────────────────


def test_get_channel_expiration_ms_returns_value(mocker):
    watch = _make_service(mocker)
    watch.redis.hget.return_value = b"1785873588000"
    assert watch.get_channel_expiration_ms() == 1785873588000


def test_get_channel_expiration_ms_none_when_no_channel(mocker):
    watch = _make_service(mocker)
    watch.redis.hget.return_value = None
    assert watch.get_channel_expiration_ms() is None


def test_get_channel_expiration_ms_none_when_unparseable(mocker):
    """Redis có key nhưng giá trị hỏng/rỗng (vd race lúc stop_channel vừa xoá,
    register_channel chưa kịp ghi) → None, không raise, để caller tự fallback."""
    watch = _make_service(mocker)
    watch.redis.hget.return_value = b""
    assert watch.get_channel_expiration_ms() is None


# ── verify_token ─────────────────────────────────────────────────────────────


def test_verify_token_match(mocker):
    watch = _make_service(mocker)
    watch.redis.hget.return_value = b"secret-token"
    assert watch.verify_token("secret-token") is True


def test_verify_token_mismatch(mocker):
    watch = _make_service(mocker)
    watch.redis.hget.return_value = b"secret-token"
    assert watch.verify_token("wrong") is False


def test_verify_token_no_channel_registered(mocker):
    watch = _make_service(mocker)
    watch.redis.hget.return_value = None
    assert watch.verify_token("anything") is False


# ── _resolve_rel_path ────────────────────────────────────────────────────────


def test_resolve_rel_path_direct_child_of_root(mocker):
    watch = _make_service(mocker)
    file = {"name": "a.pdf", "parents": ["root123"]}
    assert watch._resolve_rel_path(file, {"root123": ""}) == "a.pdf"


def test_resolve_rel_path_nested_subfolder(mocker):
    watch = _make_service(mocker)
    file = {"name": "a.pdf", "parents": ["sub1"]}
    index = {"root123": "", "sub1": "sub"}
    assert watch._resolve_rel_path(file, index) == "sub/a.pdf"


def test_resolve_rel_path_outside_scope_returns_none(mocker):
    watch = _make_service(mocker)
    file = {"name": "a.pdf", "parents": ["unrelated_folder"]}
    assert watch._resolve_rel_path(file, {"root123": ""}) is None


# ── process_notification ─────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_process_notification_no_page_token_skips(mocker):
    watch = _make_service(mocker)
    watch.redis.get.return_value = None
    result = await watch.process_notification()
    assert result == {"changed": 0, "removed": 0}
    watch.detector.emit_changed.assert_not_called()


@pytest.mark.asyncio
async def test_process_notification_emits_changed_and_removed(mocker):
    watch = _make_service(mocker)
    watch.redis.get.return_value = b"start_tok"
    mocker.patch.object(watch, "_load_folder_index", return_value={"root123": ""})

    watch.service.changes().list().execute.return_value = {
        "changes": [
            {
                "fileId": "f1",
                "removed": False,
                "file": {
                    "id": "f1",
                    "name": "new.pdf",
                    "parents": ["root123"],
                    "mimeType": "application/pdf",
                    "md5Checksum": "abc123",
                },
            },
            {
                "fileId": "f2",
                "removed": True,
                "file": {
                    "id": "f2",
                    "name": "gone.pdf",
                    "parents": ["root123"],
                    "mimeType": "application/pdf",
                },
            },
        ],
        "nextPageToken": None,
        "newStartPageToken": "new_tok",
    }

    result = await watch.process_notification()

    assert result == {"changed": 1, "removed": 1}
    watch.detector.emit_changed.assert_called_once_with(_Change("new.pdf", "abc123"))
    watch.detector.emit_removed.assert_called_once_with("gone.pdf")
    watch.redis.set.assert_any_call("gdrive:watch:page_token", "new_tok")


@pytest.mark.asyncio
async def test_process_notification_skips_files_outside_scope(mocker):
    watch = _make_service(mocker)
    watch.redis.get.return_value = b"start_tok"
    mocker.patch.object(watch, "_load_folder_index", return_value={"root123": ""})

    watch.service.changes().list().execute.return_value = {
        "changes": [
            {
                "fileId": "f9",
                "removed": False,
                "file": {
                    "id": "f9",
                    "name": "other.pdf",
                    "parents": ["some_other_drive_folder"],
                    "mimeType": "application/pdf",
                    "md5Checksum": "zzz",
                },
            },
        ],
        "nextPageToken": None,
        "newStartPageToken": "new_tok",
    }

    result = await watch.process_notification()

    assert result == {"changed": 0, "removed": 0}
    watch.detector.emit_changed.assert_not_called()


@pytest.mark.asyncio
async def test_process_notification_falls_back_to_modtime_size_key(mocker):
    """Google-native docs không có md5Checksum → dùng modifiedTime|size làm change_key."""
    watch = _make_service(mocker)
    watch.redis.get.return_value = b"start_tok"
    mocker.patch.object(watch, "_load_folder_index", return_value={"root123": ""})

    watch.service.changes().list().execute.return_value = {
        "changes": [
            {
                "fileId": "f3",
                "removed": False,
                "file": {
                    "id": "f3",
                    "name": "doc.gdoc",
                    "parents": ["root123"],
                    "mimeType": "application/vnd.google-apps.document",
                    "modifiedTime": "2026-01-01T00:00:00Z",
                    "size": "100",
                },
            },
        ],
        "nextPageToken": None,
        "newStartPageToken": "new_tok",
    }

    await watch.process_notification()

    watch.detector.emit_changed.assert_called_once_with(
        _Change("doc.gdoc", "2026-01-01T00:00:00Z|100")
    )


# ── Dedup theo 'gdrive:seen' (chống Google gửi nhiều notification cho 1 file) ──
#
# Google Changes API có thể phát NHIỀU change token riêng biệt cho CÙNG 1 file
# trong lúc xử lý 1 lần upload (thumbnail, virus scan, search index...), dù nội
# dung không hề đổi — quan sát thực tế: 6 webhook trong 25 giây cho 1 file.
# process_notification() PHẢI dedupe theo đúng state 'gdrive:seen' mà
# compute_changes() (nhánh poll) dùng, nếu không sẽ emit_changed() lại vô điều
# kiện mỗi lần → Kafka → worker xử lý lại → log lặp "Processing"/"Skipped".


def _mock_hget(watch, value: str | bytes | None) -> None:
    """Cấu hình watch.redis.hget(seen_key, rel_path) trả về ``value`` cho mọi rel_path."""
    watch.detector.seen_key = "gdrive:seen"
    watch.redis.hget.return_value = value


@pytest.mark.asyncio
async def test_process_notification_skips_changed_when_hash_unchanged(mocker):
    """Notification thừa (nội dung KHÔNG đổi so với 'gdrive:seen') → KHÔNG emit."""
    watch = _make_service(mocker)
    watch.redis.get.return_value = b"start_tok"
    mocker.patch.object(watch, "_load_folder_index", return_value={"root123": ""})
    _mock_hget(watch, "abc123")  # đúng bằng md5Checksum bên dưới

    watch.service.changes().list().execute.return_value = {
        "changes": [
            {
                "fileId": "f1",
                "removed": False,
                "file": {
                    "id": "f1",
                    "name": "new.pdf",
                    "parents": ["root123"],
                    "mimeType": "application/pdf",
                    "md5Checksum": "abc123",
                },
            }
        ],
        "nextPageToken": None,
        "newStartPageToken": "new_tok",
    }

    result = await watch.process_notification()

    assert result == {"changed": 0, "removed": 0}
    watch.detector.emit_changed.assert_not_called()


@pytest.mark.asyncio
async def test_process_notification_emits_changed_when_hash_differs(mocker):
    """Nội dung THẬT SỰ đổi (khác 'gdrive:seen') → vẫn emit bình thường."""
    watch = _make_service(mocker)
    watch.redis.get.return_value = b"start_tok"
    mocker.patch.object(watch, "_load_folder_index", return_value={"root123": ""})
    _mock_hget(watch, "old_hash")

    watch.service.changes().list().execute.return_value = {
        "changes": [
            {
                "fileId": "f1",
                "removed": False,
                "file": {
                    "id": "f1",
                    "name": "new.pdf",
                    "parents": ["root123"],
                    "mimeType": "application/pdf",
                    "md5Checksum": "new_hash",
                },
            }
        ],
        "nextPageToken": None,
        "newStartPageToken": "new_tok",
    }

    result = await watch.process_notification()

    assert result == {"changed": 1, "removed": 0}
    watch.detector.emit_changed.assert_called_once_with(_Change("new.pdf", "new_hash"))


@pytest.mark.asyncio
async def test_process_notification_skips_removed_when_never_seen(mocker):
    """Removal thừa (file chưa từng có trong 'gdrive:seen') → KHÔNG emit — khớp
    đúng ngữ nghĩa removed_set của compute_changes() (chỉ coi là removed nếu
    trước đó CÓ trong seen)."""
    watch = _make_service(mocker)
    watch.redis.get.return_value = b"start_tok"
    mocker.patch.object(watch, "_load_folder_index", return_value={"root123": ""})
    _mock_hget(watch, None)

    watch.service.changes().list().execute.return_value = {
        "changes": [
            {
                "fileId": "f2",
                "removed": True,
                "file": {"id": "f2", "name": "gone.pdf", "parents": ["root123"]},
            }
        ],
        "nextPageToken": None,
        "newStartPageToken": "new_tok",
    }

    result = await watch.process_notification()

    assert result == {"changed": 0, "removed": 0}
    watch.detector.emit_removed.assert_not_called()


@pytest.mark.asyncio
async def test_process_notification_emits_removed_when_previously_seen(mocker):
    """File TRƯỚC ĐÓ có trong 'gdrive:seen' và giờ bị xoá → vẫn emit bình thường."""
    watch = _make_service(mocker)
    watch.redis.get.return_value = b"start_tok"
    mocker.patch.object(watch, "_load_folder_index", return_value={"root123": ""})
    _mock_hget(watch, "abc123")

    watch.service.changes().list().execute.return_value = {
        "changes": [
            {
                "fileId": "f2",
                "removed": True,
                "file": {"id": "f2", "name": "gone.pdf", "parents": ["root123"]},
            }
        ],
        "nextPageToken": None,
        "newStartPageToken": "new_tok",
    }

    result = await watch.process_notification()

    assert result == {"changed": 0, "removed": 1}
    watch.detector.emit_removed.assert_called_once_with("gone.pdf")
