"""Thread-safe in-memory TTL cache service."""

from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Optional, TypeVar

try:
    from .. import config as _app_config
except (ImportError, ValueError):
    try:
        from app import config as _app_config  # type: ignore[no-redef]
    except ImportError:
        _app_config = None

logger = logging.getLogger(__name__)

T = TypeVar("T")


def _resolve_default_ttl() -> int:
    """Resolve the default cache TTL (in seconds) from app config or environment."""
    candidates: list[Any] = []
    if _app_config is not None:
        settings_obj = getattr(_app_config, "settings", None)
        if settings_obj is not None:
            candidates.extend(
                [
                    getattr(settings_obj, "CACHE_TTL", None),
                    getattr(settings_obj, "cache_ttl", None),
                    getattr(settings_obj, "DEFAULT_CACHE_TTL", None),
                    getattr(settings_obj, "default_cache_ttl", None),
                ]
            )
        candidates.extend(
            [
                getattr(_app_config, "CACHE_TTL", None),
                getattr(_app_config, "DEFAULT_CACHE_TTL", None),
            ]
        )

    for value in candidates:
        if value is not None:
            try:
                parsed = int(value)
                if parsed > 0:
                    return parsed
            except (TypeError, ValueError):
                continue

    env_ttl = os.getenv("CACHE_TTL")
    if env_ttl is not None:
        try:
            parsed = int(env_ttl)
            if parsed > 0:
                return parsed
        except ValueError:
            pass

    return 300


DEFAULT_CACHE_TTL: int = _resolve_default_ttl()


@dataclass
class _CacheEntry:
    """Internal container storing cached value and monotonic expiration."""

    value: Any
    expires_at: float
    created_at: float


class CacheService:
    """Thread-safe singleton in-memory cache with per-entry TTL support."""

    _instance: Optional[CacheService] = None
    _instance_lock: threading.Lock = threading.Lock()

    def __new__(cls, default_ttl: Optional[int] = None) -> CacheService:
        """Return the singleton CacheService instance."""
        if cls._instance is None:
            with cls._instance_lock:
                if cls._instance is None:
                    instance = super().__new__(cls)
                    instance._initialized = False
                    cls._instance = instance
        return cls._instance

    def __init__(self, default_ttl: Optional[int] = None) -> None:
        """Initialize cache storage and lock once for the singleton."""
        if getattr(self, "_initialized", False):
            if default_ttl is not None:
                self.default_ttl = max(1, int(default_ttl))
            return

        resolved_ttl = default_ttl if default_ttl is not None else _resolve_default_ttl()
        self.default_ttl: int = max(1, int(resolved_ttl))
        self._store: dict[str, _CacheEntry] = {}
        self._lock: threading.Lock = threading.Lock()
        self._hits: int = 0
        self._misses: int = 0
        self._initialized = True
        logger.debug("CacheService initialized with default_ttl=%ss", self.default_ttl)

    def get(self, key: str, default: Any = None) -> Any:
        """Retrieve a cached value by key if present and not expired.

        Args:
            key: Cache key to look up.
            default: Value returned on cache miss or expiration.

        Returns:
            The cached value if valid, otherwise ``default``.
        """
        now = time.monotonic()
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                self._misses += 1
                return default
            if now >= entry.expires_at:
                del self._store[key]
                self._misses += 1
                return default
            self._hits += 1
            return entry.value

    def set(self, key: str, value: Any, ttl: Optional[float] = None) -> None:
        """Store a value in the cache with an optional TTL override.

        Args:
            key: Cache key to write.
            value: Arbitrary value to cache.
            ttl: Time-to-live in seconds. Uses ``default_ttl`` when ``None``.
                Values ``<= 0`` remove any existing entry without caching.
        """
        effective_ttl = float(self.default_ttl if ttl is None else ttl)
        now = time.monotonic()
        with self._lock:
            if effective_ttl <= 0:
                self._store.pop(key, None)
                return
            self._store[key] = _CacheEntry(
                value=value,
                expires_at=now + effective_ttl,
                created_at=now,
            )

    def delete(self, key: str) -> bool:
        """Remove a key from the cache.

        Args:
            key: Cache key to remove.

        Returns:
            ``True`` if the key existed and was deleted, ``False`` otherwise.
        """
        with self._lock:
            existed = key in self._store
            self._store.pop(key, None)
            return existed

    def clear(self) -> int:
        """Remove all entries from the cache.

        Returns:
            Number of entries cleared.
        """
        with self._lock:
            count = len(self._store)
            self._store.clear()
            return count

    def cleanup_expired(self) -> int:
        """Purge all expired entries from the cache.

        Returns:
            Number of expired entries removed.
        """
        now = time.monotonic()
        with self._lock:
            expired_keys = [
                key for key, entry in self._store.items() if now >= entry.expires_at
            ]
            for key in expired_keys:
                del self._store[key]
            return len(expired_keys)

    def exists(self, key: str) -> bool:
        """Check whether a non-expired entry exists for ``key``."""
        now = time.monotonic()
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return False
            if now >= entry.expires_at:
                del self._store[key]
                return False
            return True

    def get_or_set(
        self,
        key: str,
        factory: Callable[[], T],
        ttl: Optional[float] = None,
    ) -> T:
        """Return cached value for ``key`` or compute, store, and return it."""
        sentinel = object()
        cached = self.get(key, default=sentinel)
        if cached is not sentinel:
            return cached
        value = factory()
        self.set(key, value, ttl=ttl)
        return value

    def stats(self) -> dict[str, Any]:
        """Return cache statistics including active entry count and hit ratio."""
        now = time.monotonic()
        with self._lock:
            active_entries = sum(
                1 for entry in self._store.values() if now < entry.expires_at
            )
            total_requests = self._hits + self._misses
            hit_rate = (self._hits / total_requests) if total_requests > 0 else 0.0
            return {
                "active_entries": active_entries,
                "total_stored": len(self._store),
                "hits": self._hits,
                "misses": self._misses,
                "hit_rate": round(hit_rate, 4),
                "default_ttl": self.default_ttl,
            }

    @classmethod
    def reset_instance(cls) -> None:
        """Reset the singleton instance (primarily for test isolation)."""
        with cls._instance_lock:
            if cls._instance is not None:
                cls._instance.clear()
            cls._instance = None


cache_service = CacheService()
