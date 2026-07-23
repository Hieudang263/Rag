"""
Test Suite cho Task 3.7.1 & 3.7.2 — Structured Logging
=======================================================

DoD 3.7.1: Log ra JSON chuẩn, mỗi dòng có request_id khớp header response.
DoD 3.7.2: Cùng 1 request → request_id trong log == header X-Request-ID trả về client.

Test checklist:
  1. JsonFormatter xuất JSON hợp lệ với đầy đủ các trường bắt buộc.
  2. JsonFormatter inject request_id từ ContextVar.
  3. JsonFormatter ghi nhận exception nếu có.
  4. request_id_context mặc định rỗng khi không có request.
  5. Middleware tự sinh UUID khi client không gửi X-Request-ID.
  6. Middleware giữ nguyên X-Request-ID mà client gửi lên.
  7. request_id trong log == X-Request-ID trả về client (DoD 3.7.2 cốt lõi).
  8. Hai request liên tiếp có request_id khác nhau (context không bị leak).
  9. setup_logging() thiết lập root logger dùng JsonFormatter.
"""

from __future__ import annotations

import json
import logging
import re
import sys
from uuid import uuid4

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient

from app.core.logging import JsonFormatter, request_id_context, setup_logging
from app.main import app

# ---------------------------------------------------------------------------
# Fixture: đăng ký route test một lần duy nhất
# ---------------------------------------------------------------------------
_test_router_registered = False
_test_router = APIRouter()
_route_logger = logging.getLogger("app.test_route")


@_test_router.get("/_test_log")
def _dummy_log_route() -> dict[str, str]:
    _route_logger.info("structured_log_test_marker")
    return {"status": "ok"}


def _ensure_test_router() -> None:
    global _test_router_registered
    if not _test_router_registered:
        app.include_router(_test_router)
        _test_router_registered = True


_ensure_test_router()
client = TestClient(app)


# ---------------------------------------------------------------------------
# Helper: LogCapture — bắt log records trực tiếp từ logging system
# ---------------------------------------------------------------------------
class LogCapture(logging.Handler):
    """Handler bắt log record để assert trong test, tránh phụ thuộc stdout."""

    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []
        self.formatted_lines: list[str] = []
        self.setFormatter(JsonFormatter())

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)
        self.formatted_lines.append(self.format(record))

    def get_json_lines(self, marker: str | None = None) -> list[dict]:
        """Parse tất cả dòng log thành JSON, lọc theo marker nếu có."""
        results = []
        for line in self.formatted_lines:
            data = json.loads(line)
            if marker is None or marker in data.get("message", ""):
                results.append(data)
        return results


@pytest.fixture()
def log_capture() -> LogCapture:
    """Fixture gắn LogCapture vào root logger, tự dọn sau test."""
    capture = LogCapture()
    capture.setLevel(logging.DEBUG)
    root = logging.getLogger()
    root.addHandler(capture)
    yield capture
    root.removeHandler(capture)


# ===================================================================
# TASK 3.7.1 — JsonFormatter & setup_logging
# ===================================================================


class TestJsonFormatter:
    """Kiểm tra JsonFormatter độc lập (không cần HTTP request)."""

    def _make_record(
        self, msg: str = "hello", level: int = logging.INFO
    ) -> logging.LogRecord:
        return logging.LogRecord(
            name="test.logger",
            level=level,
            pathname="test_file.py",
            lineno=42,
            msg=msg,
            args=(),
            exc_info=None,
        )

    # ------ 1. Output là JSON hợp lệ với đủ trường bắt buộc ------
    def test_output_is_valid_json_with_required_fields(self) -> None:
        """Mỗi dòng log phải parse được thành JSON và chứa đủ 5 trường cốt lõi."""
        formatter = JsonFormatter()
        record = self._make_record("test message")
        raw = formatter.format(record)

        data = json.loads(raw)  # Nếu raise → JSON không hợp lệ

        required_keys = {"timestamp", "level", "logger", "message", "request_id"}
        assert required_keys.issubset(
            data.keys()
        ), f"Thiếu trường bắt buộc. Có: {set(data.keys())}, cần: {required_keys}"

    # ------ 2. Inject request_id từ ContextVar ------
    def test_injects_request_id_from_context(self) -> None:
        """request_id trong JSON phải khớp giá trị đang lưu trong ContextVar."""
        token = request_id_context.set("ctx-abc-123")
        try:
            formatter = JsonFormatter()
            data = json.loads(formatter.format(self._make_record()))
            assert data["request_id"] == "ctx-abc-123"
        finally:
            request_id_context.reset(token)

    # ------ 3. request_id rỗng khi context chưa được set ------
    def test_request_id_empty_without_context(self) -> None:
        """Khi không có request nào đang xử lý, request_id phải là chuỗi rỗng."""
        formatter = JsonFormatter()
        data = json.loads(formatter.format(self._make_record()))
        assert data["request_id"] == ""

    # ------ 4. Level name hiển thị đúng ------
    @pytest.mark.parametrize(
        "level,expected",
        [
            (logging.DEBUG, "DEBUG"),
            (logging.INFO, "INFO"),
            (logging.WARNING, "WARNING"),
            (logging.ERROR, "ERROR"),
        ],
    )
    def test_level_name(self, level: int, expected: str) -> None:
        formatter = JsonFormatter()
        record = self._make_record(level=level)
        data = json.loads(formatter.format(record))
        assert data["level"] == expected

    # ------ 5. Exception info được ghi lại ------
    def test_exception_info_captured(self) -> None:
        """Khi có exception, JSON phải chứa trường 'exception'."""
        formatter = JsonFormatter()
        try:
            raise ValueError("boom")
        except ValueError:
            record = self._make_record("error happened")
            record.exc_info = sys.exc_info()

        data = json.loads(formatter.format(record))
        assert "exception" in data
        assert "ValueError" in data["exception"]
        assert "boom" in data["exception"]

    # ------ 6. Timestamp có định dạng ISO 8601 ------
    def test_timestamp_is_iso_format(self) -> None:
        formatter = JsonFormatter()
        data = json.loads(formatter.format(self._make_record()))
        # ISO 8601 pattern cơ bản: YYYY-MM-DDTHH:MM:SS...
        assert re.match(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}", data["timestamp"])

    # ------ 7. Unicode tiếng Việt không bị escape ------
    def test_unicode_not_escaped(self) -> None:
        """ensure_ascii=False → ký tự tiếng Việt phải giữ nguyên."""
        formatter = JsonFormatter()
        record = self._make_record("Xin chào thế giới")
        raw = formatter.format(record)
        assert "Xin chào thế giới" in raw  # Không bị thay bằng \\uXXXX


class TestSetupLogging:
    """Kiểm tra hàm setup_logging() cấu hình root logger đúng."""

    def test_root_logger_uses_json_formatter(self) -> None:
        """Sau khi gọi setup_logging(), root logger phải có handler dùng JsonFormatter."""
        setup_logging()
        root = logging.getLogger()
        assert len(root.handlers) >= 1
        json_handlers = [
            h for h in root.handlers if isinstance(h.formatter, JsonFormatter)
        ]
        assert (
            len(json_handlers) >= 1
        ), "Root logger không có handler dùng JsonFormatter"

    def test_setup_logging_outputs_to_stdout(self) -> None:
        """Log phải được ghi ra stdout (không phải stderr)."""
        setup_logging()
        root = logging.getLogger()
        stdout_handlers = [
            h
            for h in root.handlers
            if isinstance(h, logging.StreamHandler) and h.stream is sys.stdout
        ]
        assert len(stdout_handlers) >= 1

    def test_no_duplicate_handlers_on_repeated_setup(self) -> None:
        """Gọi setup_logging() nhiều lần không tạo duplicate handler."""
        setup_logging()
        setup_logging()
        setup_logging()
        root = logging.getLogger()
        json_handlers = [
            h for h in root.handlers if isinstance(h.formatter, JsonFormatter)
        ]
        assert len(json_handlers) == 1


# ===================================================================
# TASK 3.7.2 — request_id đồng nhất giữa server log và client response
# ===================================================================


class TestRequestIdConsistency:
    """
    DoD: Cùng 1 request → request_id trong log == header X-Request-ID trả về client.
    """

    # ------ 8. Client gửi X-Request-ID → response trả về đúng ID đó ------
    def test_client_sends_request_id_gets_it_back(self) -> None:
        custom_id = "my-custom-req-id-999"
        resp = client.get("/_test_log", headers={"X-Request-ID": custom_id})
        assert resp.status_code == 200
        assert resp.headers["X-Request-ID"] == custom_id

    # ------ 9. Client KHÔNG gửi → middleware tự sinh UUID hợp lệ ------
    def test_auto_generated_uuid_when_no_header(self) -> None:
        resp = client.get("/_test_log")
        assert resp.status_code == 200
        returned_id = resp.headers.get("X-Request-ID", "")
        assert returned_id != "", "Middleware phải tự sinh X-Request-ID"
        # Kiểm tra format UUID4
        uuid_pattern = re.compile(
            r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$",
            re.IGNORECASE,
        )
        assert uuid_pattern.match(
            returned_id
        ), f"ID tự sinh không phải UUID4 hợp lệ: {returned_id}"

    # ------ 10. request_id trong log khớp header response (DoD cốt lõi) ------
    def test_log_request_id_matches_response_header(
        self, log_capture: LogCapture
    ) -> None:
        """
        Gửi request với X-Request-ID cố định.
        Kiểm tra rằng dòng log JSON chứa request_id trùng khớp.
        """
        fixed_id = f"e2e-{uuid4()}"
        resp = client.get("/_test_log", headers={"X-Request-ID": fixed_id})

        assert resp.headers["X-Request-ID"] == fixed_id

        log_entries = log_capture.get_json_lines(marker="structured_log_test_marker")

        assert len(log_entries) >= 1, (
            "Không tìm thấy dòng log marker. "
            f"Tất cả log: {log_capture.formatted_lines}"
        )

        assert log_entries[0]["request_id"] == fixed_id, (
            f"request_id trong log ({log_entries[0]['request_id']}) "
            f"!= X-Request-ID header ({fixed_id})"
        )

    # ------ 11. Hai request liên tiếp → request_id khác nhau (không leak) ------
    def test_sequential_requests_have_distinct_ids(self) -> None:
        """Context không bị leak giữa 2 request liên tiếp."""
        resp1 = client.get("/_test_log", headers={"X-Request-ID": "req-AAA"})
        resp2 = client.get("/_test_log", headers={"X-Request-ID": "req-BBB"})

        assert resp1.headers["X-Request-ID"] == "req-AAA"
        assert resp2.headers["X-Request-ID"] == "req-BBB"

    # ------ 12. Hai request liên tiếp → log cũng có ID riêng biệt ------
    def test_sequential_requests_logs_have_distinct_ids(
        self, log_capture: LogCapture
    ) -> None:
        """Mỗi request phải ghi log với đúng request_id của nó."""
        client.get("/_test_log", headers={"X-Request-ID": "seq-111"})
        client.get("/_test_log", headers={"X-Request-ID": "seq-222"})

        marker_entries = log_capture.get_json_lines(marker="structured_log_test_marker")

        assert (
            len(marker_entries) >= 2
        ), f"Cần ít nhất 2 dòng log marker, có {len(marker_entries)}"

        assert marker_entries[0]["request_id"] == "seq-111"
        assert marker_entries[1]["request_id"] == "seq-222"

    # ------ 13. request_id reset về rỗng sau khi request kết thúc ------
    def test_context_resets_after_request(self) -> None:
        """Sau khi request kết thúc, ContextVar phải trở về default (rỗng)."""
        client.get("/_test_log", headers={"X-Request-ID": "should-be-cleared"})
        assert (
            request_id_context.get() == ""
        ), "request_id_context không được reset sau request"

    # ------ 14. Mỗi dòng log là JSON hợp lệ (end-to-end qua HTTP) ------
    def test_every_log_line_is_valid_json(self, log_capture: LogCapture) -> None:
        """Tất cả log sinh ra trong 1 request đều phải là JSON hợp lệ."""
        client.get("/_test_log", headers={"X-Request-ID": "json-check"})

        for line in log_capture.formatted_lines:
            data = json.loads(line)  # Nếu raise → log không phải JSON
            assert "timestamp" in data
            assert "level" in data
            assert "message" in data
            assert "request_id" in data
