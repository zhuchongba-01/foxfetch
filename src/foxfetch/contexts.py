"""Live ruyijs contexts, keyed by origin.

One Firefox world per origin, created on first use and dropped after `idle_seconds`
of silence or when the pool is over its cap (least recently used first). A slot owns
its lock: ruyijs contexts are not thread-safe, and MCP may serve calls concurrently.
"""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from .config import SETTINGS
from .shapes import failure


class ContextError(Exception):
    """Anything that should surface as an `env`/`context` failure, not a crash."""

    def __init__(self, message: str, kind: str = "env") -> None:
        super().__init__(message)
        self.kind = kind


@dataclass
class Slot:
    context_id: str
    origin: str
    ctx: Any
    lock: threading.RLock = field(default_factory=threading.RLock)
    created: float = field(default_factory=time.time)
    used: float = field(default_factory=time.time)
    url: str | None = None

    def touch(self) -> None:
        self.used = time.time()

    def close(self) -> None:
        try:
            self.ctx.close()
        except Exception:
            pass

    def summarize(self) -> dict[str, Any]:
        return {
            "context_id": self.context_id,
            "origin": self.origin,
            "url": self.url,
            "age_s": round(time.time() - self.created, 1),
            "idle_s": round(time.time() - self.used, 1),
        }


def origin_of(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme.lower() not in {"http", "https"} or not parts.netloc:
        raise ContextError(f"url must be an absolute http(s) URL, got {url!r}", "nav")
    scheme = parts.scheme.lower()
    return f"{scheme}://{parts.netloc.lower()}"


class ContextPool:
    def __init__(self, max_contexts: int | None = None, idle_seconds: int | None = None) -> None:
        self._slots: dict[str, Slot] = {}
        self._lock = threading.RLock()
        self._max = max_contexts if max_contexts is not None else SETTINGS.max_contexts
        self._idle = idle_seconds if idle_seconds is not None else SETTINGS.idle_seconds
        self._reaper = threading.Thread(target=self._reap_loop, name="foxfetch-reaper", daemon=True)
        self._stop = threading.Event()
        self._reaper.start()

    # ── lookup ──────────────────────────────────────────────────────────────

    def get(self, context_id: str | None = None, url: str | None = None) -> Slot:
        """Find a live slot by id or by the origin of `url`."""
        with self._lock:
            if context_id:
                slot = self._slots.get(context_id)
                if slot is None:
                    raise ContextError(f"no live context {context_id!r}; it was closed, idled out, or never opened", "context")
                return slot
            if not url:
                raise ContextError("pass url or context_id: neither was given", "context")
            origin = origin_of(url)
            slot = self._by_origin(origin)
            if slot is None:
                raise ContextError(
                    f"no live context for {origin}; pass url again with a call that creates one",
                    "context",
                )
            return slot

    def _by_origin(self, origin: str) -> Slot | None:
        candidates = [s for s in self._slots.values() if s.origin == origin]
        if not candidates:
            return None
        return max(candidates, key=lambda s: s.used)

    def has_origin(self, url: str) -> bool:
        try:
            origin = origin_of(url)
        except ContextError:
            return False
        with self._lock:
            return self._by_origin(origin) is not None

    # ── creation ────────────────────────────────────────────────────────────

    def open(
        self,
        url: str,
        *,
        proxy: str | None = None,
        fingerprint: dict[str, Any] | None = None,
        http_timeout: float | None = None,
        timeout_s: float = 30.0,
    ) -> Slot:
        origin = origin_of(url)
        with self._lock:
            existing = self._by_origin(origin)
            if existing is not None:
                existing.touch()
                return existing
            self._evict_if_full()
            slot = self._spawn(origin, proxy=proxy, fingerprint=fingerprint, http_timeout=http_timeout, timeout_s=timeout_s)
            self._slots[slot.context_id] = slot
            return slot

    def _spawn(
        self,
        origin: str,
        *,
        proxy: str | None,
        fingerprint: dict[str, Any] | None,
        http_timeout: float | None,
        timeout_s: float,
    ) -> Slot:
        try:
            from ruyijs import Context  # type: ignore[import-untyped]
        except ImportError as error:  # pragma: no cover - depends on the host
            raise ContextError(f"ruyijs is not importable: {error}. Run: pip install -U ruyijs", "env") from error

        kwargs: dict[str, Any] = {"timeout": float(timeout_s)}
        if proxy:
            kwargs["proxy"] = proxy
        if http_timeout is not None:
            kwargs["http_timeout"] = float(http_timeout)
        try:
            ctx = Context(**kwargs)
        except Exception as error:
            raise ContextError(f"cannot start the Firefox engine: {error}", "env") from error
        if fingerprint:
            try:
                ctx.configure_fingerprint(fingerprint)
            except Exception as error:
                try:
                    ctx.close()
                finally:
                    raise ContextError(f"fingerprint rejected: {error}", "env") from error
        return Slot(context_id=f"ctx-{uuid.uuid4().hex[:10]}", origin=origin, ctx=ctx)

    def _evict_if_full(self) -> None:
        if len(self._slots) < self._max:
            return
        victim = min(self._slots.values(), key=lambda s: s.used)
        del self._slots[victim.context_id]
        victim.close()

    # ── teardown ────────────────────────────────────────────────────────────

    def close(self, context_id: str) -> bool:
        with self._lock:
            slot = self._slots.pop(context_id, None)
        if slot is None:
            return False
        slot.close()
        return True

    def close_origin(self, url: str) -> int:
        origin = origin_of(url)
        with self._lock:
            victims = [s for s in self._slots.values() if s.origin == origin]
            for slot in victims:
                del self._slots[slot.context_id]
        for slot in victims:
            slot.close()
        return len(victims)

    def close_all(self) -> int:
        with self._lock:
            victims = list(self._slots.values())
            self._slots.clear()
        for slot in victims:
            slot.close()
        return len(victims)

    def inventory(self) -> list[dict[str, Any]]:
        with self._lock:
            return [slot.summarize() for slot in self._slots.values()]

    # ── idle reaping ────────────────────────────────────────────────────────

    def _reap_loop(self) -> None:
        interval = max(2.0, min(15.0, self._idle / 4))
        while not self._stop.wait(interval):
            cutoff = time.time() - self._idle
            with self._lock:
                dead = [s for s in self._slots.values() if s.used < cutoff]
                for slot in dead:
                    del self._slots[slot.context_id]
            for slot in dead:
                slot.close()

    def shutdown(self) -> None:
        self._stop.set()
        self.close_all()


POOL = ContextPool()


def as_failure(error: Exception) -> dict[str, Any]:
    """Map pool/engine exceptions onto the uniform failure payload."""
    if isinstance(error, ContextError):
        return failure(str(error), kind=error.kind)
    name = type(error).__name__
    if name == "JSError":
        return failure(str(getattr(error, "message", error)), kind="js", error_name=getattr(error, "name", None))
    if "timeout" in name.lower() or "deadline" in str(error).lower():
        return failure(f"{name}: {error}", kind="timeout")
    return failure(f"{name}: {error}", kind="internal")
