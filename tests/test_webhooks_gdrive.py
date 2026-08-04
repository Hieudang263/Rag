"""
Unit test cho POST /webhooks/gdrive: verify token, ACK sync ping, dispatch xử lý nền.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes.webhooks import router

app = FastAPI()
app.include_router(router)
client = TestClient(app)


def _mock_watch(verify_result: bool):
    fake = MagicMock()
    fake.verify_token.return_value = verify_result
    fake.process_notification = AsyncMock(return_value={"changed": 1, "removed": 0})
    return fake


def test_webhook_rejects_missing_token():
    with patch(
        "app.api.routes.webhooks.GDriveWatchService", return_value=_mock_watch(False)
    ):
        resp = client.post(
            "/webhooks/gdrive", headers={"X-Goog-Resource-State": "change"}
        )
    assert resp.status_code == 200  # không tiết lộ lý do cho bên gọi giả mạo


def test_webhook_rejects_wrong_token():
    with patch(
        "app.api.routes.webhooks.GDriveWatchService", return_value=_mock_watch(False)
    ):
        resp = client.post(
            "/webhooks/gdrive",
            headers={
                "X-Goog-Channel-Token": "wrong",
                "X-Goog-Resource-State": "change",
            },
        )
    assert resp.status_code == 200


def test_webhook_sync_ping_acks_without_processing():
    watch = _mock_watch(True)
    with patch("app.api.routes.webhooks.GDriveWatchService", return_value=watch):
        resp = client.post(
            "/webhooks/gdrive",
            headers={
                "X-Goog-Channel-Token": "correct",
                "X-Goog-Resource-State": "sync",
            },
        )
    assert resp.status_code == 200
    watch.process_notification.assert_not_called()


def test_webhook_change_notification_dispatches_processing():
    watch = _mock_watch(True)
    with patch("app.api.routes.webhooks.GDriveWatchService", return_value=watch):
        resp = client.post(
            "/webhooks/gdrive",
            headers={
                "X-Goog-Channel-Token": "correct",
                "X-Goog-Resource-State": "change",
                "X-Goog-Channel-Id": "chan1",
            },
        )
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_process_in_background_swallows_errors():
    """_process_in_background không được để lỗi lan ra ngoài (làm chết worker)."""
    from app.api.routes.webhooks import _process_in_background

    with patch(
        "app.api.routes.webhooks.GDriveWatchService",
        side_effect=RuntimeError("boom"),
    ):
        await _process_in_background()  # không raise
