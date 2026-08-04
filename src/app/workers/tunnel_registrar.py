"""
Tunnel Registrar — tự động dò URL Cloudflare Quick Tunnel, KHÔNG dán tay
=========================================================================
``cloudflared`` (quick tunnel) sinh 1 URL public MỚI mỗi lần container khởi
động lại. Thay vì phải ``docker compose logs cloudflared`` rồi dán tay vào
``.env`` + restart scheduler, worker này:

  1. Poll endpoint metrics nội bộ của cloudflared (``/quicktunnel``, trả JSON
     ``{"hostname": "xxx.trycloudflare.com"}``) — tài liệu chính thức của
     cloudflared cho quick tunnel, không phải parse log (dễ vỡ khi đổi format).
  2. Khi URL đổi (lần đầu hoặc do cloudflared restart) → ghi vào Redis
     (``gdrive:watch:base_url``, đọc bởi ``GDriveWatchService``) + publish
     pubsub ``gdrive:webhook_url_changed`` để ``scheduler`` đăng ký lại kênh
     NGAY LẬP TỨC, không cần chờ hết chu kỳ gia hạn định kỳ.

Không cần credentials Drive gì — worker này chỉ biết mỗi việc "URL public bây
giờ là gì", tách biệt hoàn toàn khỏi logic nghiệp vụ GDrive.
"""

from __future__ import annotations

import asyncio
import logging
import signal

import httpx

from app.core.config import settings
from app.core.job_store import get_redis_client

logger = logging.getLogger(__name__)

BASE_URL_KEY = "gdrive:watch:base_url"
NOTIFY_CHANNEL = "gdrive:webhook_url_changed"


async def _fetch_quicktunnel_url() -> str | None:
    """Gọi endpoint metrics của cloudflared. Trả None nếu chưa sẵn sàng/lỗi
    (best-effort — cloudflared có thể chưa kịp lên hoặc chưa cấp URL xong)."""
    url = f"http://{settings.cloudflared_metrics_addr}/quicktunnel"
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            hostname = resp.json().get("hostname")
            return f"https://{hostname}" if hostname else None
    except Exception:  # noqa: BLE001 - best-effort, thử lại vòng sau
        return None


class TunnelRegistrar:
    def __init__(self) -> None:
        self.redis = get_redis_client()
        self._running = False

    def _current_stored_url(self) -> str | None:
        raw = self.redis.get(BASE_URL_KEY)
        return raw.decode() if isinstance(raw, bytes) else raw

    async def run_forever(self) -> None:
        self._running = True
        interval = settings.tunnel_registrar_poll_seconds
        logger.info(
            "TunnelRegistrar: bắt đầu dò URL qua %s mỗi %ss.",
            settings.cloudflared_metrics_addr,
            interval,
        )
        while self._running:
            current = await _fetch_quicktunnel_url()
            if current:
                previous = await asyncio.to_thread(self._current_stored_url)
                channel_exists = await asyncio.to_thread(
                    self.redis.hexists, "gdrive:watch:channel", "id"
                )
                if current != previous or not channel_exists:
                    await asyncio.to_thread(self.redis.set, BASE_URL_KEY, current)
                    await asyncio.to_thread(self.redis.publish, NOTIFY_CHANNEL, current)
                    logger.info(
                        "TunnelRegistrar: URL public %s → '%s' (đã báo scheduler).",
                        "mới" if previous is None else "đổi",
                        current,
                    )
            await asyncio.sleep(interval)

    def stop(self) -> None:
        self._running = False


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    registrar = TunnelRegistrar()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, registrar.stop)
    logger.info("Đang khởi chạy TunnelRegistrar process...")
    await registrar.run_forever()


if __name__ == "__main__":
    asyncio.run(main())
