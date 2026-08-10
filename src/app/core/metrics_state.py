import time
from threading import Lock


class MetricsState:
    """Lưu số liệu runtime trong bộ nhớ.

    Reset khi container restart — chấp nhận được cho task này.
    """

    def __init__(self):
        self._start_time = time.time()
        self._lock = Lock()
        self._total_requests = 0
        self._error_requests = 0

    def record_request(self, is_error: bool) -> None:
        with self._lock:
            self._total_requests += 1
            if is_error:
                self._error_requests += 1

    @property
    def uptime_seconds(self) -> float:
        return round(time.time() - self._start_time, 3)

    @property
    def total_requests(self) -> int:
        return self._total_requests

    @property
    def error_requests(self) -> int:
        return self._error_requests

    @property
    def error_rate(self) -> float:
        if self._total_requests == 0:
            return 0.0
        return round(self._error_requests / self._total_requests, 4)


metrics_state = MetricsState()
