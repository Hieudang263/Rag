import json
import logging
import sys
from contextvars import ContextVar
from datetime import datetime
from typing import Any

request_id_context: ContextVar[str] = ContextVar("request_id", default="")


class JsonFormatter(logging.Formatter):
    """
    Format logs as JSON objects.
    Automatically injects request_id from context variables.
    """

    def format(self, record: logging.LogRecord) -> str:
        log_record: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created)
            .astimezone()
            .isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": request_id_context.get(),
        }

        if record.exc_info:
            log_record["exception"] = self.formatException(record.exc_info)

        # Thêm các trường extra phổ biến (nếu có)
        if hasattr(record, "token_usage"):
            log_record["token_usage"] = record.token_usage  # type: ignore

        return json.dumps(log_record, ensure_ascii=False)


def setup_logging(level: int = logging.INFO) -> None:
    """
    Configure the root logger to use JsonFormatter.
    """
    # Xóa các handler hiện tại để tránh duplicate log
    root_logger = logging.getLogger()
    for handler in root_logger.handlers[:]:
        root_logger.removeHandler(handler)

    root_logger.setLevel(level)

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root_logger.addHandler(handler)

    # Đảm bảo app logger (nếu có) cũng không bị lọc
    logging.getLogger("app").setLevel(level)
