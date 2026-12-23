"""Monotonic world version counter for incremental public reads."""

import threading


class WorldVersion:
    """Thread-safe counter. It grows by one on every committed world change."""

    def __init__(self) -> None:
        self._value = 0
        self._lock = threading.Lock()

    @property
    def value(self) -> int:
        return self._value

    def bump(self) -> int:
        with self._lock:
            self._value += 1
            return self._value
