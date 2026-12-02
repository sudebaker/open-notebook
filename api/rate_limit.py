"""In-memory login rate limiting.

Each client is tracked by a token bucket keyed by ``(normalised_username,
client_ip)``. A bucket holds at most :data:`LOGIN_RATE_LIMIT_CAPACITY` tokens
and refills one token every :data:`LOGIN_RATE_LIMIT_REFILL_SECONDS` seconds, so
five failed attempts from the same username and address exhaust it and the
next attempt must wait.

The state is process-local and intentionally not shared: the deployment is a
single API process, and losing the counters on restart is an acceptable
trade-off for keeping login independent of the database.
"""

import math
import threading
import time
from typing import Dict, Optional, Tuple

LOGIN_RATE_LIMIT_CAPACITY: int = 5
LOGIN_RATE_LIMIT_REFILL_SECONDS: int = 30

# Buckets idle for longer than this have refilled completely and are dropped
# so a long-running process cannot accumulate one entry per username/IP pair.
_BUCKET_IDLE_SECONDS: float = 600.0

LoginKey = Tuple[str, str]


class TokenBucket:
    """A single token bucket that refills linearly over time."""

    __slots__ = ("tokens", "updated_at")

    def __init__(
        self,
        *,
        tokens: float = float(LOGIN_RATE_LIMIT_CAPACITY),
        updated_at: Optional[float] = None,
    ) -> None:
        self.tokens = tokens
        self.updated_at = time.monotonic() if updated_at is None else updated_at

    def consume(self, now: Optional[float] = None) -> Tuple[bool, int]:
        """Try to take one token.

        Returns ``(allowed, retry_after_seconds)``. ``retry_after_seconds`` is
        ``0`` when the attempt is allowed, otherwise the whole number of
        seconds until the next token is available (at least one).
        """
        now = time.monotonic() if now is None else now
        elapsed = max(0.0, now - self.updated_at)
        self.tokens = min(
            float(LOGIN_RATE_LIMIT_CAPACITY),
            self.tokens + elapsed / LOGIN_RATE_LIMIT_REFILL_SECONDS,
        )
        self.updated_at = now

        if self.tokens >= 1.0:
            self.tokens -= 1.0
            return True, 0

        retry_after = math.ceil((1.0 - self.tokens) * LOGIN_RATE_LIMIT_REFILL_SECONDS)
        return False, max(1, retry_after)


class LoginRateLimiter:
    """Thread-safe registry of per-client token buckets."""

    def __init__(self) -> None:
        self._buckets: Dict[LoginKey, TokenBucket] = {}
        self._lock = threading.Lock()

    def consume(self, key: LoginKey) -> Tuple[bool, int]:
        """Consume one attempt for ``key``; thread-safe."""
        now = time.monotonic()
        with self._lock:
            self._prune(now)
            bucket = self._buckets.get(key)
            if bucket is None:
                bucket = TokenBucket(updated_at=now)
                self._buckets[key] = bucket
            return bucket.consume(now)

    def reset(self, key: LoginKey) -> None:
        """Forget ``key``'s history, for example after a successful login."""
        with self._lock:
            self._buckets.pop(key, None)

    def clear(self) -> None:
        """Drop every bucket."""
        with self._lock:
            self._buckets.clear()

    def _prune(self, now: float) -> None:
        """Drop buckets that have been idle long enough to refill completely."""
        stale = [
            key
            for key, bucket in self._buckets.items()
            if now - bucket.updated_at > _BUCKET_IDLE_SECONDS
        ]
        for key in stale:
            del self._buckets[key]


login_rate_limiter = LoginRateLimiter()
