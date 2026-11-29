"""Pool bookkeeping, tested without starting the engine."""

from __future__ import annotations

import time

import pytest

from foxfetch.contexts import ContextError, ContextPool, Slot, origin_of


class FakeEngine:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


def make_slot(origin: str = "https://x.test", *, context_id: str = "ctx-1", used: float | None = None) -> Slot:
    slot = Slot(context_id=context_id, origin=origin, ctx=FakeEngine())
    if used is not None:
        slot.used = used
    return slot


@pytest.mark.parametrize(
    "url,expected",
    [
        ("https://Example.COM/a?b=1", "https://example.com"),
        ("http://x.test:8080/p", "http://x.test:8080"),
        ("https://x.test", "https://x.test"),
    ],
)
def test_origin_normalisation(url: str, expected: str) -> None:
    assert origin_of(url) == expected


@pytest.mark.parametrize("url", ["file:///etc/passwd", "about:blank", "not a url", ""])
def test_origin_rejects_non_http(url: str) -> None:
    with pytest.raises(ContextError) as excinfo:
        origin_of(url)
    assert excinfo.value.kind == "nav"


def test_get_without_identity_explains_the_fix() -> None:
    pool = ContextPool(max_contexts=1)
    try:
        with pytest.raises(ContextError) as excinfo:
            pool.get()
        assert excinfo.value.kind == "context"
        assert "url" in str(excinfo.value)
    finally:
        pool.shutdown()


def test_unknown_context_id_is_a_context_error() -> None:
    pool = ContextPool(max_contexts=1)
    try:
        with pytest.raises(ContextError) as excinfo:
            pool.get(context_id="ctx-missing")
        assert excinfo.value.kind == "context"
    finally:
        pool.shutdown()


def test_lookup_by_origin_prefers_the_freshest_slot() -> None:
    pool = ContextPool(max_contexts=4)
    try:
        stale = make_slot(context_id="ctx-stale", used=time.time() - 100)
        fresh = make_slot(context_id="ctx-fresh", used=time.time())
        pool._slots[stale.context_id] = stale
        pool._slots[fresh.context_id] = fresh
        assert pool.get(url="https://x.test/page").context_id == "ctx-fresh"
        assert pool.has_origin("https://x.test") is True
        assert pool.has_origin("https://other.test") is False
    finally:
        pool.shutdown()


def test_close_origin_only_closes_matching_slots() -> None:
    pool = ContextPool(max_contexts=4)
    try:
        keep = make_slot(origin="https://keep.test", context_id="ctx-keep")
        drop = make_slot(origin="https://drop.test", context_id="ctx-drop")
        pool._slots[keep.context_id] = keep
        pool._slots[drop.context_id] = drop
        assert pool.close_origin("https://drop.test") == 1
        assert list(pool._slots) == ["ctx-keep"]
        assert isinstance(drop.ctx, FakeEngine) and drop.ctx.closed is True
        assert isinstance(keep.ctx, FakeEngine) and keep.ctx.closed is False
    finally:
        pool.shutdown()


def test_eviction_drops_the_least_recently_used_slot() -> None:
    pool = ContextPool(max_contexts=2)
    try:
        old = make_slot(context_id="ctx-old", used=time.time() - 500)
        recent = make_slot(context_id="ctx-recent", used=time.time())
        pool._slots[old.context_id] = old
        pool._slots[recent.context_id] = recent
        pool._evict_if_full()
        assert list(pool._slots) == ["ctx-recent"]
        assert isinstance(old.ctx, FakeEngine) and old.ctx.closed is True
    finally:
        pool.shutdown()


def test_inventory_reports_live_slots() -> None:
    pool = ContextPool(max_contexts=2)
    try:
        pool._slots["ctx-a"] = make_slot(context_id="ctx-a")
        report = pool.inventory()
        assert report[0]["context_id"] == "ctx-a"
        assert report[0]["origin"] == "https://x.test"
    finally:
        pool.shutdown()
