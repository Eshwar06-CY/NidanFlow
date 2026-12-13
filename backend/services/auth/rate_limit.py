"""Bounded, thread-safe authentication rate limiter (QA2-SEC-001).

Design & deployment note:
- Uses a bounded sliding-window store (`max_keys` with stale-key eviction) so memory
  usage cannot grow unboundedly under abuse.
- Protects BOTH client-IP and SHA-256-hashed-account buckets to prevent credential
  stuffing and brute force without storing raw emails or permanently locking users.
- Ignores spoofable `X-Forwarded-For` headers by default; uses `request.client.host`.
- Single-process scope: for multi-worker / multi-instance production deployments,
  place a shared limiter (e.g., Redis-backed limiter or Nginx `limit_req_zone`) in front.
"""
from __future__ import annotations

from collections import deque
import hashlib
import math
import threading
import time

from fastapi import HTTPException, Request

from config import settings


class SlidingWindowRateLimiter:
    def __init__(self, *, max_keys: int = 10_000) -> None:
        self._max_keys = max_keys
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}

    def _evict_expired(self, now: float, window_seconds: float) -> None:
        cutoff = now - window_seconds
        stale_keys = [k for k, q in self._buckets.items() if not q or q[-1] <= cutoff]
        for k in stale_keys:
            self._buckets.pop(k, None)
        # Hard cap safeguard against memory pressure
        if len(self._buckets) > self._max_keys:
            overflow = len(self._buckets) - self._max_keys
            for k in list(self._buckets.keys())[:overflow]:
                self._buckets.pop(k, None)

    def check(self, key: str, *, limit: int, window_seconds: int) -> tuple[bool, int]:
        """Record an attempt and return (allowed, retry_after_seconds)."""
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            q = self._buckets.get(key)
            if q is None:
                if len(self._buckets) >= self._max_keys:
                    self._evict_expired(now, window_seconds)
                q = deque()
                self._buckets[key] = q
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= limit:
                retry_after = max(1, int(math.ceil(q[0] + window_seconds - now)))
                return False, retry_after
            q.append(now)
            return True, 0

    def reset_key(self, key: str) -> None:
        with self._lock:
            self._buckets.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._buckets.clear()


auth_rate_limiter = SlidingWindowRateLimiter(max_keys=10_000)


def _client_ip_key(request: Request, scope: str) -> str:
    # Do NOT trust spoofable X-Forwarded-For unless explicitly behind a trusted proxy.
    ip = (request.client.host if request.client else "unknown") or "unknown"
    return f"{scope}:ip:{ip}"


def _account_key(email: str, scope: str) -> str:
    normalized = (email or "").strip().lower().encode("utf-8")
    digest = hashlib.sha256(normalized).hexdigest()[:24]
    return f"{scope}:acct:{digest}"


def enforce_auth_rate_limit(
    request: Request,
    *,
    scope: str,
    email: str = "",
    ip_limit: int | None = None,
    account_limit: int | None = None,
    window_seconds: int | None = None,
) -> None:
    if not settings.AUTH_RATE_LIMIT_ENABLED:
        return
    win = window_seconds or settings.AUTH_RATE_LIMIT_WINDOW_SECONDS
    ip_max = ip_limit or settings.AUTH_RATE_LIMIT_IP_MAX
    acct_max = account_limit or settings.AUTH_RATE_LIMIT_ACCOUNT_MAX

    allowed_ip, retry_ip = auth_rate_limiter.check(
        _client_ip_key(request, scope), limit=ip_max, window_seconds=win
    )
    if not allowed_ip:
        raise HTTPException(
            status_code=429,
            detail="Too many authentication attempts. Please wait and try again.",
            headers={"Retry-After": str(retry_ip)},
        )

    if email and email.strip():
        allowed_acct, retry_acct = auth_rate_limiter.check(
            _account_key(email, scope), limit=acct_max, window_seconds=win
        )
        if not allowed_acct:
            raise HTTPException(
                status_code=429,
                detail="Too many authentication attempts. Please wait and try again.",
                headers={"Retry-After": str(retry_acct)},
            )


def reset_account_rate_limit(*, scope: str, email: str) -> None:
    if email and email.strip():
        auth_rate_limiter.reset_key(_account_key(email, scope))
