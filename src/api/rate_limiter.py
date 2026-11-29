"""
Thread-safe rate limiting shared by all requests of one API client.
"""

import threading
import time
from contextlib import contextmanager
from typing import Callable, Iterator, Optional


class RateLimiter:
    """Token bucket plus a cap on concurrent requests.

    ``clock`` and ``sleep`` are injectable so tests do not have to wait.
    """

    def __init__(
        self,
        requests_per_minute: int,
        max_concurrent: int,
        clock: Optional[Callable[[], float]] = None,
        sleep: Optional[Callable[[float], None]] = None,
    ) -> None:
        if requests_per_minute <= 0 or max_concurrent <= 0:
            raise ValueError("requests_per_minute and max_concurrent must be positive")
        self._rate = requests_per_minute / 60.0
        self._capacity = float(max_concurrent)
        self._clock = clock or time.monotonic
        self.sleep = sleep or time.sleep
        self._tokens = 0.0
        self._updated = self._clock()
        self._blocked_until = self._updated
        self._lock = threading.Lock()
        self._semaphore = threading.BoundedSemaphore(max_concurrent)

    def acquire(self) -> None:
        """Block until one request may be sent."""
        while True:
            with self._lock:
                now = self._clock()
                if now >= self._blocked_until:
                    elapsed = max(0.0, now - self._updated)
                    self._tokens = min(self._capacity, self._tokens + elapsed * self._rate)
                    self._updated = now
                    if self._tokens >= 1 - 1e-9:
                        self._tokens -= 1
                        return
                    wait = (1 - self._tokens) / self._rate
                else:
                    wait = self._blocked_until - now
            self.sleep(max(wait, 1e-6))

    def pause(self, seconds: float) -> None:
        """Stop all callers for *seconds* (used for ``Retry-After``)."""
        with self._lock:
            until = self._clock() + seconds
            if until > self._blocked_until:
                self._blocked_until = until
                self._tokens = 0.0
                self._updated = until

    @contextmanager
    def slot(self) -> Iterator[None]:
        """Hold one of the concurrency slots and consume one token."""
        with self._semaphore:
            self.acquire()
            yield
