"""
Test CORSMiddleware trong app.main — chỉ bật khi CORS_ORIGINS có giá trị
trong .env (an toàn theo mặc định, không whitelist origin nào nếu không cấu
hình).

Middleware được đăng ký 1 LẦN lúc import module (`app.main`), nên test này
reload `app.core.config` + `app.main` sau khi patch env var để mô phỏng cấu
hình khác nhau, và LUÔN reload lại về trạng thái gốc (không CORS_ORIGINS) khi
xong — tránh làm lệch trạng thái cho các test khác dùng chung
`from app.main import app` (vd tests/test_system_health.py).
"""

from __future__ import annotations

import importlib

import pytest
from fastapi.testclient import TestClient


def _reload_main():
    import app.core.config as config_module
    import app.main as main_module

    importlib.reload(config_module)
    importlib.reload(main_module)
    return main_module.app


@pytest.fixture
def reload_main_with_cors(monkeypatch):
    def _apply(cors_origins_env: str):
        monkeypatch.setenv("CORS_ORIGINS", cors_origins_env)
        return _reload_main()

    yield _apply

    # Khôi phục về trạng thái gốc (KHÔNG CORS_ORIGINS) cho test khác chạy sau.
    monkeypatch.delenv("CORS_ORIGINS", raising=False)
    _reload_main()


def test_cors_disabled_by_default(reload_main_with_cors):
    app = reload_main_with_cors("")
    client = TestClient(app)
    resp = client.get("/health", headers={"Origin": "https://random-site.example.com"})
    assert "access-control-allow-origin" not in resp.headers


def test_cors_enabled_for_configured_origin(reload_main_with_cors):
    app = reload_main_with_cors("https://allowed.example.com")
    client = TestClient(app)
    resp = client.get("/health", headers={"Origin": "https://allowed.example.com"})
    assert (
        resp.headers.get("access-control-allow-origin") == "https://allowed.example.com"
    )


def test_cors_rejects_origin_not_in_list(reload_main_with_cors):
    app = reload_main_with_cors("https://allowed.example.com")
    client = TestClient(app)
    resp = client.get("/health", headers={"Origin": "https://not-allowed.example.com"})
    assert "access-control-allow-origin" not in resp.headers


def test_cors_trailing_slash_in_env_is_normalized(reload_main_with_cors):
    """Edge case 4: origin trong .env có dấu / cuối vẫn phải khớp Origin header
    (KHÔNG có dấu / cuối) mà trình duyệt gửi thật — nếu không normalize,
    CORS bị chặn âm thầm dù đã cấu hình đúng domain."""
    app = reload_main_with_cors("https://allowed.example.com/")
    client = TestClient(app)
    resp = client.get("/health", headers={"Origin": "https://allowed.example.com"})
    assert (
        resp.headers.get("access-control-allow-origin") == "https://allowed.example.com"
    )
