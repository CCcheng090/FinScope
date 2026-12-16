"""Graceful Redis client for caching, single-flight locks, rate limiting, and Pub/Sub.

When ``FINSCOPE_REDIS_URL`` is unset (local desktop dev / unit tests), every
primitive degrades cleanly to an in-process thread-safe fallback so the codebase
has zero hard dependency on a running Redis server during local development.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterator
from contextlib import contextmanager
import json
from threading import Lock
import time
from typing import Any
import uuid


_RELEASE_LOCK_LUA = """
if redis.call("get", KEYS[1]) == ARGV[1] then
    return redis.call("del", KEYS[1])
else
    return 0
end
"""


class RedisService:
    """Thin wrapper over ``redis.Redis`` with clean in-process fallback."""

    def __init__(self, redis_url: str | None = None) -> None:
        self.redis_url = (redis_url or "").strip() or None
        self._client: Any | None = None
        self._local_lock = Lock()
        self._local_locks: dict[str, float] = {}
        self._local_rate: dict[str, deque[float]] = {}
        self._local_cache: dict[str, tuple[float, str]] = {}

    @property
    def enabled(self) -> bool:
        return self.redis_url is not None

    def _get_client(self) -> Any | None:
        if not self.redis_url:
            return None
        if self._client is None:
            import redis

            self._client = redis.Redis.from_url(
                self.redis_url,
                decode_responses=True,
                socket_connect_timeout=2.0,
                socket_timeout=3.0,
            )
        return self._client

    def ping(self) -> bool:
        client = self._get_client()
        if client is None:
            return False
        try:
            return bool(client.ping())
        except Exception:
            return False

    @contextmanager
    def distributed_lock(self, key: str, *, ttl_seconds: int = 120) -> Iterator[bool]:
        """Try to acquire an exclusive lock; yields ``True`` if acquired, else ``False``."""

        namespaced = f"finscope:lock:{key}"
        token = uuid.uuid4().hex
        client = self._get_client()
        if client is not None:
            acquired = False
            try:
                acquired = bool(client.set(namespaced, token, nx=True, ex=max(1, int(ttl_seconds))))
            except Exception:
                acquired = True  # fail-open on transient Redis hiccup
            try:
                yield acquired
            finally:
                if acquired:
                    try:
                        client.eval(_RELEASE_LOCK_LUA, 1, namespaced, token)
                    except Exception:
                        pass
            return

        now = time.monotonic()
        with self._local_lock:
            exp = self._local_locks.get(namespaced, 0.0)
            acquired = exp <= now
            if acquired:
                self._local_locks[namespaced] = now + max(1, int(ttl_seconds))
        try:
            yield acquired
        finally:
            if acquired:
                with self._local_lock:
                    self._local_locks.pop(namespaced, None)

    def check_rate_limit(
        self, key: str, *, max_requests: int, window_seconds: int,
    ) -> tuple[bool, int]:
        """Return ``(allowed, remaining)`` for a fixed/sliding window rate limit."""

        limit = max(1, int(max_requests))
        window = max(1, int(window_seconds))
        namespaced = f"finscope:rl:{key}"
        client = self._get_client()
        if client is not None:
            try:
                pipe = client.pipeline()
                pipe.incr(namespaced)
                pipe.ttl(namespaced)
                count, ttl = pipe.execute()
                if int(ttl) < 0:
                    client.expire(namespaced, window)
                allowed = int(count) <= limit
                return allowed, max(0, limit - int(count))
            except Exception:
                return True, limit

        now = time.monotonic()
        cutoff = now - window
        with self._local_lock:
            bucket = self._local_rate.setdefault(namespaced, deque())
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                return False, 0
            bucket.append(now)
            return True, max(0, limit - len(bucket))

    def cache_get_json(self, key: str) -> Any | None:
        namespaced = f"finscope:cache:{key}"
        client = self._get_client()
        if client is not None:
            try:
                raw = client.get(namespaced)
                return json.loads(raw) if raw is not None else None
            except Exception:
                return None
        now = time.monotonic()
        with self._local_lock:
            entry = self._local_cache.get(namespaced)
            if entry is None:
                return None
            exp, raw = entry
            if exp <= now:
                self._local_cache.pop(namespaced, None)
                return None
            try:
                return json.loads(raw)
            except Exception:
                return None

    def cache_set_json(self, key: str, value: Any, *, ttl_seconds: int = 120) -> None:
        namespaced = f"finscope:cache:{key}"
        serialized = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        client = self._get_client()
        if client is not None:
            try:
                client.set(namespaced, serialized, ex=max(1, int(ttl_seconds)))
            except Exception:
                pass
            return
        with self._local_lock:
            self._local_cache[namespaced] = (time.monotonic() + max(1, int(ttl_seconds)), serialized)

    def cache_delete_prefix(self, prefix: str) -> int:
        full_prefix = f"finscope:cache:{prefix}"
        client = self._get_client()
        if client is not None:
            deleted = 0
            try:
                keys = list(client.scan_iter(match=f"{full_prefix}*", count=200))
                if keys:
                    deleted = int(client.delete(*keys))
            except Exception:
                pass
            return deleted
        with self._local_lock:
            keys = [k for k in self._local_cache if k.startswith(full_prefix)]
            for k in keys:
                self._local_cache.pop(k, None)
            return len(keys)

    def publish_job_event(self, job_id: str, payload: dict[str, Any]) -> None:
        channel = f"finscope:job:{job_id}"
        client = self._get_client()
        if client is None:
            return
        try:
            client.publish(channel, json.dumps(payload, ensure_ascii=False))
        except Exception:
            pass

    def subscribe_job_events(self, job_id: str, *, timeout_seconds: float = 2.0):
        """Return a Redis PubSub object subscribed to ``job_id`` or ``None``."""

        client = self._get_client()
        if client is None:
            return None
        try:
            pubsub = client.pubsub(ignore_subscribe_messages=True)
            pubsub.subscribe(f"finscope:job:{job_id}")
            return pubsub
        except Exception:
            return None
