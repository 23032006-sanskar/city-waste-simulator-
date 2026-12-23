"""Small in-memory sliding-window rate limiter (per process)."""

import threading
import time
from collections import deque


class RateLimiter:
    def __init__(self, max_calls: int, window_seconds: float = 60.0, clock=time.monotonic) -> None:
        self._max_calls = max(0, int(max_calls))
        self._window = float(window_seconds)
        self._clock = clock
        self._calls: deque[float] = deque()
        self._lock = threading.Lock()

    def allow(self) -> bool:
        if self._max_calls == 0:
            return True
        now = self._clock()
        with self._lock:
            while self._calls and now - self._calls[0] >= self._window:
                self._calls.popleft()
            if len(self._calls) >= self._max_calls:
                return False
            self._calls.append(now)
            return True
