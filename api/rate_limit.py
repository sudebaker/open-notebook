"""In-memory login rate limiting.

Two token buckets guard ``POST /auth/login``:

* ``(normalised_username, client_ip)`` — five attempts, one token refilled
  every 30 seconds. This is the historical per-account limit and successful
  login clears it.
* client IP alone — twenty attempts, one token refilled every 10 seconds,
  checked *before* the username bucket. PBKDF2 at 600k iterations costs roughly
  0.31 s per attempt, so without this second bucket an attacker could rotate
  usernames and get an unlimited supply of fresh per-username buckets, turning
  login into a CPU amplification primitive. The wider burst tolerates shared
  NAT addresses while still capping the sustained work one address can cause;
  it is not reset on success, so a valid account cannot be used to refill it.

Both buckets answer ``429`` with the same ``Retry-After`` contract. The state
is process-local and intentionally not shared: the deployment is a single API
process, and losing the counters on restart is an acceptable trade-off for
keeping login independent of the database.
"""

import math
import threading
import time
from typing import Dict, Optional, Tuple

LOGIN_RATE_LIMIT_CAPACITY: int = 5
LOGIN_RATE_LIMIT_REFILL_SECONDS: int = 30

LOGIN_IP_RATE_LIMIT_CAPACITY: int = 20
LOGIN_IP_RATE_LIMIT_REFILL_SECONDS: int = 10

# Buckets idle for longer than this have refilled completely and are dropped
# so a long-running process cannot accumulate one entry per username/IP pair.
_BUCKET_IDLE_SECONDS: float = 600.0

LoginKey = Tuple[str, str]


class TokenBucket:
    """A single token bucket that refills linearly over time."""

    __slots__ = ("tokens", "updated_at", "capacity", "refill_seconds")

    def __init__(
        self,
        *,
        tokens: Optional[float] = None,
        updated_at: Optional[float] = None,
        capacity: float = float(LOGIN_RATE_LIMIT_CAPACITY),
        refill_seconds: float = float(LOGIN_RATE_LIMIT_REFILL_SECONDS),
    ) -> None:
        self.capacity = capacity
        self.refill_seconds = refill_seconds
        self.tokens = capacity if tokens is None else tokens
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
            self.capacity,
            self.tokens + elapsed / self.refill_seconds,
        )
        self.updated_at = now

        if self.tokens >= 1.0:
            self.tokens -= 1.0
            return True, 0

        retry_after = math.ceil((1.0 - self.tokens) * self.refill_seconds)
        return False, max(1, retry_after)


class LoginRateLimiter:
    """Thread-safe registry of per-client token buckets."""

    def __init__(
        self,
        *,
        capacity: float = float(LOGIN_RATE_LIMIT_CAPACITY),
        refill_seconds: float = float(LOGIN_RATE_LIMIT_REFILL_SECONDS),
    ) -> None:
        self._capacity = capacity
        self._refill_seconds = refill_seconds
        self._buckets: Dict[LoginKey, TokenBucket] = {}
        self._lock = threading.Lock()

    def consume(self, key: LoginKey) -> Tuple[bool, int]:
        """Consume one attempt for ``key``; thread-safe."""
        now = time.monotonic()
        with self._lock:
            self._prune(now)
            bucket = self._buckets.get(key)
            if bucket is None:
                bucket = TokenBucket(
                    updated_at=now,
                    capacity=self._capacity,
                    refill_seconds=self._refill_seconds,
                )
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
login_ip_rate_limiter = LoginRateLimiter(
    capacity=float(LOGIN_IP_RATE_LIMIT_CAPACITY),
    refill_seconds=float(LOGIN_IP_RATE_LIMIT_REFILL_SECONDS),
)
