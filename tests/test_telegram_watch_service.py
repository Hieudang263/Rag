"""
Unit tests cho TelegramWatchService: đăng ký webhook (setWebhook), verify secret
token, và xử lý update đến (parse document -> FileIngestEvent tham chiếu, lọc
extension không hỗ trợ, phản hồi ack đúng chat).
"""

from __future__ import annotations

import dataclasses
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.config import settings
from app.services.telegram_watch_service import TelegramWatchService


def _make_service(mocker, token: str = "bot-token-123") -> TelegramWatchService:
    """``Settings`` là frozen dataclass -> không patch attribute trực tiếp được.
    ``token`` chỉ đọc 1 lần vào ``self.token`` lúc __init__ nên set thẳng sau khi
    tạo instance là đủ, không cần patch settings."""
    mocker.patch(
        "app.services.telegram_watch_service.get_redis_client",
        return_value=MagicMock(),
    )
    mocker.patch(
        "app.services.telegram_watch_service.QdrantClient",
        return_value=MagicMock(),
    )
    service = TelegramWatchService()
    service.token = token
    return service


# ── register_webhook ─────────────────────────────────────────────────────────


def test_register_webhook_fails_without_token(mocker):
    service = _make_service(mocker, token="")
    assert service.register_webhook() is False


def test_register_webhook_fails_without_base_url(mocker):
    service = _make_service(mocker)
    service.redis.get.return_value = None  # Redis lẫn settings đều trống
    mocker.patch(
        "app.services.telegram_watch_service.settings",
        dataclasses.replace(settings, gdrive_webhook_base_url=""),
    )
    assert service.register_webhook() is False


def test_register_webhook_success(mocker):
    service = _make_service(mocker)
    service.redis.get.return_value = b"https://example.trycloudflare.com"
    set_webhook = mocker.patch(
        "app.services.telegram_watch_service.telegram_client.set_webhook",
        return_value=True,
    )

    assert service.register_webhook() is True
    args = set_webhook.call_args.args
    assert args[0] == "bot-token-123"
    assert args[1] == "https://example.trycloudflare.com/webhooks/telegram"


def test_register_webhook_reuses_stored_secret(mocker):
    service = _make_service(mocker)
    service.redis.get.side_effect = lambda key: (
        b"https://example.trycloudflare.com"
        if key == "gdrive:watch:base_url"
        else b"already-stored-secret"
    )
    set_webhook = mocker.patch(
        "app.services.telegram_watch_service.telegram_client.set_webhook",
        return_value=True,
    )

    service.register_webhook()
    assert set_webhook.call_args.args[2] == "already-stored-secret"


# ── verify_token ─────────────────────────────────────────────────────────────


def test_verify_token_matches_stored_secret(mocker):
    service = _make_service(mocker)
    service.redis.get.return_value = b"the-secret"
    assert service.verify_token("the-secret") is True
    assert service.verify_token("wrong") is False
    assert service.verify_token(None) is False


# ── handle_update ────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_handle_update_emits_event_for_supported_document(mocker):
    service = _make_service(mocker)
    send_event = mocker.patch(
        "app.services.telegram_watch_service.kafka_producer.send_event",
        new_callable=AsyncMock,
    )
    send_message = mocker.patch(
        "app.services.telegram_watch_service.telegram_client.send_message"
    )

    update = {
        "message": {
            "chat": {"id": 42},
            "document": {"file_id": "FILE123", "file_name": "hop_dong.pdf"},
        }
    }
    await service.handle_update(update)

    send_event.assert_awaited_once()
    call = send_event.call_args
    assert call.kwargs["topic"] is not None
    event_value = call.kwargs["value"]
    assert event_value["source_path"] == "telegram/42/hop_dong.pdf"
    assert event_value["remote_ref"] == "telegram:FILE123"
    assert event_value["connector"] == "telegram"
    assert event_value["change_type"] == "created"
    send_message.assert_called_once()
    assert "Đã nhận" in send_message.call_args.args[2]


@pytest.mark.asyncio
async def test_handle_update_ignores_message_without_document(mocker):
    service = _make_service(mocker)
    send_event = mocker.patch(
        "app.services.telegram_watch_service.kafka_producer.send_event",
        new_callable=AsyncMock,
    )

    await service.handle_update({"message": {"chat": {"id": 1}, "text": "hi"}})

    send_event.assert_not_awaited()


@pytest.mark.asyncio
async def test_handle_update_rejects_unsupported_extension(mocker):
    service = _make_service(mocker)
    send_event = mocker.patch(
        "app.services.telegram_watch_service.kafka_producer.send_event",
        new_callable=AsyncMock,
    )
    send_message = mocker.patch(
        "app.services.telegram_watch_service.telegram_client.send_message"
    )

    update = {
        "message": {
            "chat": {"id": 42},
            "document": {"file_id": "FILE123", "file_name": "virus.exe"},
        }
    }
    await service.handle_update(update)

    send_event.assert_not_awaited()
    send_message.assert_called_once()
    assert "Không hỗ trợ" in send_message.call_args.args[2]


# ── Lệnh text (/list, /delete, /help) ────────────────────────────────────────


def _cmd_update(text: str, chat_id: int = 42) -> dict:
    return {"message": {"chat": {"id": chat_id}, "text": text}}


@pytest.mark.asyncio
async def test_help_command_replies_with_usage(mocker):
    service = _make_service(mocker)
    send_message = mocker.patch(
        "app.services.telegram_watch_service.telegram_client.send_message"
    )

    await service.handle_update(_cmd_update("/help"))

    send_message.assert_called_once()
    text = send_message.call_args.args[2]
    assert "/list" in text and "/delete" in text


@pytest.mark.asyncio
async def test_list_command_empty(mocker):
    service = _make_service(mocker)
    service.qdrant.get_all_sources.return_value = set()
    send_message = mocker.patch(
        "app.services.telegram_watch_service.telegram_client.send_message"
    )

    await service.handle_update(_cmd_update("/list"))

    assert "Chưa có tài liệu nào" in send_message.call_args.args[2]


@pytest.mark.asyncio
async def test_list_command_shows_only_this_chats_files(mocker):
    service = _make_service(mocker)
    service.qdrant.get_all_sources.return_value = {
        "telegram/42/lab1.pdf",
        "telegram/42/bao_cao.docx",
    }
    send_message = mocker.patch(
        "app.services.telegram_watch_service.telegram_client.send_message"
    )

    await service.handle_update(_cmd_update("/list"))

    # Lọc đúng namespace của chat này (prefix truyền vào get_all_sources).
    assert service.qdrant.get_all_sources.call_args.kwargs["prefix"] == "telegram/42/"
    text = send_message.call_args.args[2]
    assert "lab1.pdf" in text and "bao_cao.docx" in text


@pytest.mark.asyncio
async def test_delete_command_emits_removed_event(mocker):
    service = _make_service(mocker)
    service.qdrant.get_all_sources.return_value = {"telegram/42/lab1.pdf"}
    send_event = mocker.patch(
        "app.services.telegram_watch_service.kafka_producer.send_event",
        new_callable=AsyncMock,
    )
    mocker.patch("app.services.telegram_watch_service.telegram_client.send_message")

    await service.handle_update(_cmd_update("/delete lab1.pdf"))

    send_event.assert_awaited_once()
    event_value = send_event.call_args.kwargs["value"]
    assert event_value["source_path"] == "telegram/42/lab1.pdf"
    assert event_value["change_type"] == "removed"
    assert event_value["connector"] == "telegram"
    # REMOVED không cần remote_ref (worker không fetch gì khi xóa).
    assert event_value["remote_ref"] is None


@pytest.mark.asyncio
async def test_delete_command_unknown_file_does_not_emit(mocker):
    service = _make_service(mocker)
    service.qdrant.get_all_sources.return_value = {"telegram/42/khac.pdf"}
    send_event = mocker.patch(
        "app.services.telegram_watch_service.kafka_producer.send_event",
        new_callable=AsyncMock,
    )
    send_message = mocker.patch(
        "app.services.telegram_watch_service.telegram_client.send_message"
    )

    await service.handle_update(_cmd_update("/delete khong_ton_tai.pdf"))

    send_event.assert_not_awaited()
    assert "Không tìm thấy" in send_message.call_args.args[2]


@pytest.mark.asyncio
async def test_delete_command_without_filename_shows_syntax(mocker):
    service = _make_service(mocker)
    send_event = mocker.patch(
        "app.services.telegram_watch_service.kafka_producer.send_event",
        new_callable=AsyncMock,
    )
    send_message = mocker.patch(
        "app.services.telegram_watch_service.telegram_client.send_message"
    )

    await service.handle_update(_cmd_update("/delete"))

    send_event.assert_not_awaited()
    assert "Thiếu tên file" in send_message.call_args.args[2]


@pytest.mark.asyncio
async def test_command_with_bot_suffix_is_recognised(mocker):
    """Trong group, Telegram gửi lệnh kèm tên bot: '/list@my_bot'."""
    service = _make_service(mocker)
    service.qdrant.get_all_sources.return_value = set()
    send_message = mocker.patch(
        "app.services.telegram_watch_service.telegram_client.send_message"
    )

    await service.handle_update(_cmd_update("/list@fpt_rag_bot"))

    assert "Chưa có tài liệu nào" in send_message.call_args.args[2]


@pytest.mark.asyncio
async def test_unknown_command_suggests_help(mocker):
    service = _make_service(mocker)
    send_message = mocker.patch(
        "app.services.telegram_watch_service.telegram_client.send_message"
    )

    await service.handle_update(_cmd_update("/abcxyz"))

    assert "/help" in send_message.call_args.args[2]


@pytest.mark.asyncio
async def test_plain_text_message_is_ignored(mocker):
    """Tin nhắn thường (không phải lệnh, không có file) -> không làm gì cả."""
    service = _make_service(mocker)
    send_event = mocker.patch(
        "app.services.telegram_watch_service.kafka_producer.send_event",
        new_callable=AsyncMock,
    )
    send_message = mocker.patch(
        "app.services.telegram_watch_service.telegram_client.send_message"
    )

    await service.handle_update(_cmd_update("chào bot"))

    send_event.assert_not_awaited()
    send_message.assert_not_called()
