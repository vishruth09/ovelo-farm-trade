"""Simple in-process sliding-window rate limiter.

For multi-instance production deployments, swap the backend for a shared store (e.g. Redis) behind the same
`RateLimiter.hit` interface.
"""
import threading
import time
from collections import defaultdict, deque

from fastapi import Request

from app.core.config import settings
from app.core.errors import DomainError


class RateLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int, window_s: int = 60) -> bool:
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and now - q[0] > window_s:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = RateLimiter()


def rate_limit(bucket: str, limit: int | None = None):
    def dep(request: Request) -> None:
        ip = request.client.host if request.client else "unknown"
        if not limiter.hit(f"{bucket}:{ip}", limit or settings.RATE_LIMIT_AUTH_PER_MINUTE):
            raise DomainError("Too many attempts. Please wait a minute and try again.", "rate_limited", 429)

    return dep
