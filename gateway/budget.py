"""
Keeping ShopSplain free to run.

Two guards sit in front of the paid-or-rate-limited LLM providers:

* AnswerCache: a verdict or a first question about a product is answered by an LLM
  once, then served from Redis for CACHE_TTL_SECONDS. Product pages are viewed again
  and again, so most requests never reach a provider.
* DailyQuota: a per-provider count of LLM calls for the current UTC day. When a
  provider reaches its configured cap (set a little under its free tier), the router
  skips it for the rest of the day, without counting a failure against its breaker,
  and the request moves on to the next engine and finally the offline rules engine.

Both use Redis when it is available and fall back to process memory otherwise.
"""

import hashlib
import json
import logging
import threading
import time
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, Optional, Tuple

import redis

logger = logging.getLogger("shopsplain.budget")

CACHE_PREFIX = "cache:v1:"
QUOTA_PREFIX = "quota:"


def fingerprint(*parts: Any) -> str:
    """Stable hash of JSON-serialisable parts (dict keys sorted, whitespace-normalised strings)."""
    def norm(value: Any) -> Any:
        if isinstance(value, str):
            return " ".join(value.lower().split())
        if isinstance(value, dict):
            return {k: norm(v) for k, v in sorted(value.items())}
        if isinstance(value, (list, tuple)):
            return [norm(v) for v in value]
        return value

    blob = json.dumps([norm(p) for p in parts], sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:32]


class AnswerCache:
    """JSON answer cache with a TTL, in Redis or a bounded in-memory LRU."""

    def __init__(self, redis_client: Optional[redis.Redis], ttl_seconds: int, max_local: int = 500):
        self.redis = redis_client
        self.ttl = ttl_seconds
        self._local: "OrderedDict[str, Tuple[float, str]]" = OrderedDict()
        self._max_local = max_local
        self._lock = threading.Lock()

    @property
    def enabled(self) -> bool:
        return self.ttl > 0

    def get(self, key: str) -> Optional[Dict[str, Any]]:
        if not self.enabled:
            return None
        raw = None
        if self.redis is not None:
            try:
                raw = self.redis.get(CACHE_PREFIX + key)
            except redis.RedisError as exc:
                logger.warning("Cache read failed, using memory: %s", exc)
        if raw is None:
            with self._lock:
                hit = self._local.get(key)
                if hit and hit[0] > time.time():
                    self._local.move_to_end(key)
                    raw = hit[1]
                elif hit:
                    del self._local[key]
        if raw is None:
            return None
        try:
            return json.loads(raw)
        except (TypeError, ValueError):
            return None

    def set(self, key: str, value: Dict[str, Any]) -> None:
        if not self.enabled:
            return
        raw = json.dumps(value, ensure_ascii=False)
        if self.redis is not None:
            try:
                self.redis.set(CACHE_PREFIX + key, raw, ex=self.ttl)
                return
            except redis.RedisError as exc:
                logger.warning("Cache write failed, using memory: %s", exc)
        with self._lock:
            self._local[key] = (time.time() + self.ttl, raw)
            self._local.move_to_end(key)
            while len(self._local) > self._max_local:
                self._local.popitem(last=False)


class DailyQuota:
    """Counts LLM calls per provider per UTC day against configured caps."""

    def __init__(self, redis_client: Optional[redis.Redis], limits: Dict[str, int],
                 paid: Iterable[str] = (), require_shared: bool = False):
        self.redis = redis_client
        self.limits = {k: int(v) for k, v in (limits or {}).items() if int(v) > 0}
        # Paid providers fail closed: no cap, or no working shared counter, means no call.
        self.paid = set(paid or ())
        # True when Redis is meant to hold the counters (USE_REDIS). Then a missing
        # Redis client means the gateway couldn't connect, not that it runs locally.
        self.require_shared = require_shared
        self._local: Dict[str, int] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _day() -> str:
        return datetime.now(timezone.utc).strftime("%Y%m%d")

    def _key(self, provider: str) -> str:
        return f"{QUOTA_PREFIX}{provider}:{self._day()}"

    def used(self, provider: str) -> int:
        key = self._key(provider)
        if self.redis is not None:
            try:
                return int(self.redis.get(key) or 0)
            except redis.RedisError:
                pass
        with self._lock:
            return self._local.get(key, 0)

    def limit(self, provider: str) -> Optional[int]:
        return self.limits.get(provider)

    def has_room(self, provider: str) -> bool:
        cap = self.limit(provider)
        return cap is None or self.used(provider) < cap

    def consume(self, provider: str) -> int:
        """Record one call. Returns the new count for today."""
        key = self._key(provider)
        if self.redis is not None:
            try:
                pipe = self.redis.pipeline()
                pipe.incr(key)
                pipe.expire(key, 2 * 86400)
                return int(pipe.execute()[0])
            except redis.RedisError as exc:
                logger.warning("Quota write failed, using memory: %s", exc)
        with self._lock:
            self._local[key] = self._local.get(key, 0) + 1
            return self._local[key]

    def try_acquire(self, provider: str) -> Tuple[bool, str]:
        """Reserve one call atomically. Returns (allowed, reason).

        reason is "" when allowed, otherwise "daily_limit", "no_cap" (a paid provider
        without a configured cap) or "counter_unavailable" (a paid provider while the
        shared counter can't be used).
        """
        cap = self.limit(provider)
        paid = provider in self.paid
        if paid and cap is None:
            return False, "no_cap"
        key = self._key(provider)
        if self.redis is not None:
            try:
                pipe = self.redis.pipeline()
                pipe.incr(key)
                pipe.expire(key, 2 * 86400)
                count = int(pipe.execute()[0])
                if cap is not None and count > cap:
                    try:
                        self.redis.decr(key)
                    except redis.RedisError:
                        pass
                    return False, "daily_limit"
                return True, ""
            except redis.RedisError as exc:
                if paid:
                    logger.warning("Quota counter unavailable; refusing paid provider '%s': %s", provider, exc)
                    return False, "counter_unavailable"
                logger.warning("Quota write failed, using memory: %s", exc)
        elif paid and self.require_shared:
            return False, "counter_unavailable"
        with self._lock:
            count = self._local.get(key, 0) + 1
            if cap is not None and count > cap:
                return False, "daily_limit"
            self._local[key] = count
            return True, ""

    def snapshot(self, providers) -> Dict[str, Dict[str, Optional[int]]]:
        return {p: {"used": self.used(p), "limit": self.limit(p)} for p in providers}
