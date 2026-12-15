"""Sliding-window rate limiting and brute-force protection."""

from collections import defaultdict, deque
from threading import Lock
import time

from app.core.exceptions import RateLimitError


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window rate limiter keyed by scope + identifier."""

    def __init__(self) -> None:
        self._buckets: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def check_and_record(self, key: str, *, max_attempts: int, window_seconds: int) -> None:
        """Record an attempt and raise RateLimitError if the window quota is exceeded."""
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            bucket = self._buckets[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= max_attempts:
                retry_after = max(int(bucket[0] + window_seconds - now) + 1, 1)
                raise RateLimitError(
                    message="Too many requests. Please wait before trying again.",
                    retry_after=retry_after,
                )
            bucket.append(now)

    def reset(self, key: str | None = None) -> None:
        """Clear rate-limit buckets (used for successful login cleanup or tests)."""
        with self._lock:
            if key is None:
                self._buckets.clear()
            else:
                self._buckets.pop(key, None)


rate_limiter = SlidingWindowRateLimiter()
