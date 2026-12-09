"""Small in-memory caches (one process, lost on restart: no Redis needed).

TTLCache = an LRU dict where every entry also expires after `ttl` seconds.
It is thread-safe (FastAPI runs sync endpoints in a thread pool, runs live in the
event loop), and it counts hits/misses so the admin panel can show if it helps.

What is cached (see where each cache is used):
* llm     -> an agent's validated answer for exactly the same prompt, model and user
             (profiler/planner on the same bot, judges on the same reply, reporter...)
* reports -> a finished run's parsed report and its Markdown (reports never change)

Keys that hold user data always start with the user's uid, so one user's cached
answer can never be served to another user.
"""
import hashlib
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from typing import Any

from agent_tester.config import get_settings

_MISSING = object()


def make_key(*parts: Any) -> str:
    """Stable short key from any strings: sha256, so prompts aren't kept twice in memory."""
    h = hashlib.sha256()
    for p in parts:
        h.update(str(p).encode("utf-8", "replace"))
        h.update(b"\x1f")                     # separator: ("ab","c") != ("a","bc")
    return h.hexdigest()


class TTLCache:
    def __init__(self, name: str, max_items: int, ttl_s: float, clock: Callable[[], float] = time.monotonic):
        self.name = name
        self.max_items = max_items
        self.ttl_s = ttl_s
        self._clock = clock
        self._data: OrderedDict[str, tuple[float, Any]] = OrderedDict()
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            item = self._data.get(key, _MISSING)
            if item is _MISSING:
                self.misses += 1
                return default
            expires, value = item               # type: ignore[misc]
            if expires < self._clock():
                del self._data[key]
                self.misses += 1
                return default
            self._data.move_to_end(key)         # recently used: evicted last
            self.hits += 1
            return value

    def set(self, key: str, value: Any, ttl_s: float | None = None) -> None:
        with self._lock:
            self._data[key] = (self._clock() + (ttl_s or self.ttl_s), value)
            self._data.move_to_end(key)
            while len(self._data) > self.max_items:
                self._data.popitem(last=False)

    def delete_prefix(self, prefix: str) -> int:
        """Drop every key that starts with prefix (e.g. one user's entries)."""
        with self._lock:
            gone = [k for k in self._data if k.startswith(prefix)]
            for k in gone:
                del self._data[k]
            return len(gone)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()
            self.hits = self.misses = 0

    def __len__(self) -> int:
        return len(self._data)

    def stats(self) -> dict:
        total = self.hits + self.misses
        return {"name": self.name, "items": len(self._data), "max_items": self.max_items,
                "ttl_s": self.ttl_s, "hits": self.hits, "misses": self.misses,
                "hit_rate": round(self.hits / total, 3) if total else 0.0}


_caches: dict[str, TTLCache] = {}
_registry_lock = threading.Lock()


def get_cache(name: str, ttl_s: float | None = None, max_items: int | None = None) -> TTLCache:
    """One shared cache per name, sized from settings (CACHE_TTL_S, CACHE_MAX_ITEMS)."""
    with _registry_lock:
        c = _caches.get(name)
        if c is None:
            s = get_settings()
            c = _caches[name] = TTLCache(name, max_items or s.cache_max_items, ttl_s or s.cache_ttl_s)
        return c


def enabled() -> bool:
    return get_settings().cache_enabled


def all_stats() -> list[dict]:
    with _registry_lock:
        return [c.stats() for c in _caches.values()]


def clear_all() -> None:
    with _registry_lock:
        for c in _caches.values():
            c.clear()


def reset() -> None:
    """Tests: forget every cache (settings may have changed)."""
    with _registry_lock:
        _caches.clear()
