"""Tests for the global rate limiter."""

import threading

from src.api.rate_limiter import RateLimiter
from tests.fakes.fake_asana import FakeClock


def make_limiter(clock: FakeClock, per_minute: int = 120) -> RateLimiter:
    return RateLimiter(per_minute, 4, clock=clock.monotonic, sleep=clock.sleep)


def test_300_requests_at_120_per_minute_take_at_least_150_seconds() -> None:
    clock = FakeClock()
    limiter = make_limiter(clock)
    for _ in range(300):
        limiter.acquire()
    assert 150 - 1e-6 <= clock.now < 152


def test_pause_blocks_all_callers() -> None:
    clock = FakeClock()
    limiter = make_limiter(clock)
    limiter.pause(30)
    limiter.acquire()
    assert clock.now >= 30


def test_slot_limits_concurrency() -> None:
    limiter = RateLimiter(10**6, 2)
    running, peak = [0], [0]
    lock = threading.Lock()
    gate = threading.Event()

    def work() -> None:
        with limiter.slot():
            with lock:
                running[0] += 1
                peak[0] = max(peak[0], running[0])
            gate.wait(0.05)
            with lock:
                running[0] -= 1

    threads = [threading.Thread(target=work) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert peak[0] == 2
