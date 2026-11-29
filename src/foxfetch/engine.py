"""The five page-facing tools, implemented once for every entry point."""

from __future__ import annotations

import functools
import glob
import json
import os
import shutil
import time
from pathlib import Path
from typing import Any, Callable, TypeVar, cast

from . import doctor as doctor_module
from .config import SETTINGS
from .contexts import POOL, ContextError, Slot, as_failure, origin_of
from .shapes import (
    as_text,
    clip_text,
    dumps,
    ensure_artifacts_dir,
    failure,
    prune_artifacts,
    purge_artifacts,
    spill,
    tail,
)

READY_PROBE = "JSON.stringify([document.readyState, String(location.href), !!document.body, document.body ? document.body.childElementCount : 0])"
SETTLE_BUDGET_MS = 20_000
SETTLE_STEPS = (50, 100, 200)
NO_CONTEXT_HINT = "no live context for that origin. Pass url to open one; a context dies on idle, on close, or when the pool evicts it."


def _widen(payload: dict[str, Any], **empty: Any) -> dict[str, Any]:
    """Give a failure the same keys as its success payload, so callers never branch on absence."""
    for key, filler in empty.items():
        payload.setdefault(key, filler)
    return payload


RUN_EMPTY: dict[str, Any] = {"context_id": None, "origin": None, "url": None, "created": False,
                             "text": "", "value": None, "console": [], "net": [], "truncated": False,
                             "bytes": 0, "spilled_to": None, "elapsed_ms": 0}
NET_EMPTY: dict[str, Any] = {"context_id": None, "origin": None, "net": [], "console": []}
HANDOFF_EMPTY: dict[str, Any] = {"context_id": None, "origin": None, "url": None, "user_agent": None,
                                 "cookies": [], "local_storage": {}, "script": None, "script_path": None,
                                 "chromium_available": False, "note": None, "text": "", "truncated": False}


def _artifact_state() -> dict[str, Any]:
    """What this service is still holding on disk, right now."""
    directory = SETTINGS.artifacts
    files = 0
    total = 0
    oldest: float | None = None
    now = time.time()
    if directory.is_dir():
        try:
            for entry in directory.iterdir():
                try:
                    if not entry.is_file():
                        continue
                    stat = entry.stat()
                except OSError:
                    continue
                files += 1
                total += stat.st_size
                age = now - stat.st_mtime
                oldest = age if oldest is None else max(oldest, age)
        except OSError:
            pass
    return {"files": files, "bytes": total, "oldest_age_s": int(oldest) if oldest is not None else 0}


def _artifact_hint() -> dict[str, Any]:
    """Attach the pending-artifact state to every tool response.

    The agent reads tool results, not documentation, so the reminder has to arrive with the
    data. It stays silent for the first few minutes (a run legitimately produces files
    mid-task) and disappears on its own once `cleanup` runs.
    """
    state = _artifact_state()
    reminder = None
    if state["files"] and SETTINGS.remind_after_seconds and state["oldest_age_s"] >= SETTINGS.remind_after_seconds:
        reminder = (
            f"{state['files']} artifact(s) ({state['bytes']} bytes) written by this service are still on disk, "
            f"the oldest {state['oldest_age_s']} s ago. They can contain live cookies and tokens: call "
            f"`cleanup` once the task is delivered, keeping any file the user still needs via `keep`."
        )
    return {"artifacts_pending": state, "reminder": reminder}


F = TypeVar("F", bound=Callable[..., dict[str, Any]])


def _with_hint(fn: F) -> F:
    """Every public tool result carries the artifact reminder."""

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> dict[str, Any]:
        result = fn(*args, **kwargs)
        try:
            result.update(_artifact_hint())
        except Exception:
            pass
        return result

    return cast(F, wrapper)


# ── navigation ──────────────────────────────────────────────────────────────


def _same_url(here: str, expected: str) -> bool:
    """Browsers normalise away a trailing slash; a bare string compare never matches."""
    if here == expected:
        return True
    return here.rstrip("/") == expected.rstrip("/")


def _settle(slot: Slot, expected_url: str | None, budget_ms: int = SETTLE_BUDGET_MS) -> bool:
    """Advance until the target document is committed, parsed and has a body."""
    deadline = time.monotonic() + budget_ms / 1000
    index = 0
    while True:
        try:
            state = slot.ctx.eval(READY_PROBE, to_py=True)
            ready, here, has_body, children = json.loads(state)
        except Exception:
            ready, here, has_body, children = "", "", False, 0
        if ready == "complete" and has_body and children > 0 and (expected_url is None or _same_url(here, expected_url)):
            slot.url = here or slot.url
            return True
        if time.monotonic() >= deadline:
            return False
        slot.ctx.advance(SETTLE_STEPS[min(index, len(SETTLE_STEPS) - 1)])
        index += 1


def _navigate(slot: Slot, url: str, budget_ms: int) -> dict[str, Any] | None:
    slot.ctx.navigate(url)
    slot.url = url
    if _settle(slot, url, budget_ms):
        return None
    return failure(
        f"navigation produced an empty document after {budget_ms} ms ({url}); the page may need more time or a real browser",
        kind="nav",
    )


def _acquire(
    url: str | None,
    context_id: str | None,
    *,
    proxy: str | None,
    fingerprint: dict[str, Any] | None,
    timeout_ms: int,
) -> tuple[Slot, bool]:
    """Return (slot, created). Without url/context_id only existing slots qualify."""
    if context_id or (url and POOL.has_origin(url)):
        return POOL.get(context_id=context_id, url=url), False
    if not url:
        raise ContextError(NO_CONTEXT_HINT, "context")
    return POOL.open(url, proxy=proxy, fingerprint=fingerprint, timeout_s=timeout_ms / 1000), True


def _paged(
    url: str | None,
    context_id: str | None,
    *,
    proxy: str | None = None,
    fingerprint: dict[str, Any] | None = None,
    timeout_ms: int,
) -> tuple[Slot, bool, dict[str, Any] | None]:
    """Acquire a slot and make sure it shows `url`. Returns (slot, created, problem).

    A context that is already on the requested URL is reused as-is: re-navigating would
    throw away the JS world a previous call built up.
    """
    slot, created = _acquire(url, context_id, proxy=proxy, fingerprint=fingerprint, timeout_ms=timeout_ms)
    if not url:
        return slot, created, None
    if not created and slot.url and _same_url(slot.url, url):
        return slot, created, None
    return slot, created, _navigate(slot, url, timeout_ms)


# ── tools ───────────────────────────────────────────────────────────────────


@_with_hint
def run(
    js: str,
    url: str | None = None,
    context_id: str | None = None,
    advance_ms: int | None = None,
    read: str | None = None,
    proxy: str | None = None,
    fingerprint: dict[str, Any] | None = None,
    timeout_ms: int | None = None,
    max_bytes: int | None = None,
) -> dict[str, Any]:
    budget = int(timeout_ms or SETTINGS.default_timeout_ms)
    cap = int(max_bytes or SETTINGS.max_bytes)
    started = time.monotonic()
    try:
        slot, created, problem = _paged(
            url, context_id, proxy=proxy, fingerprint=fingerprint, timeout_ms=budget
        )
    except ContextError as error:
        return _widen(as_failure(error), **RUN_EMPTY)
    if problem is not None:
        return _widen(problem, **RUN_EMPTY)

    with slot.lock:
        slot.touch()
        try:
            value = slot.ctx.eval(js, filename="tool.js", to_py=True)
            if advance_ms:
                slot.ctx.advance(int(advance_ms))
            if read:
                value = slot.ctx.eval(read, filename="read.js", to_py=True)
            slot.touch()
        except Exception as error:
            return _widen(as_failure(error), **RUN_EMPTY)
        logs = _logs(slot, 40)

    text, truncated, size = clip_text(as_text(value), cap)
    payload: dict[str, Any] = {
        "ok": True,
        "context_id": slot.context_id,
        "origin": slot.origin,
        "url": slot.url,
        "created": created,
        "text": text,
        "value": value if not truncated else text,
        "console": logs["console"],
        "net": logs["net"],
        "truncated": truncated,
        "bytes": size,
        "spilled_to": None,
        "elapsed_ms": int((time.monotonic() - started) * 1000),
        "error": None,
        "error_kind": None,
    }
    if truncated:
        payload["spilled_to"] = spill("value", as_text(value))
    return payload


@_with_hint
def net(url: str | None = None, context_id: str | None = None, count: int = 50) -> dict[str, Any]:
    try:
        slot = POOL.get(context_id=context_id, url=url)
    except ContextError as error:
        return _widen(as_failure(error), **NET_EMPTY)
    with slot.lock:
        slot.touch()
        logs = _logs(slot, max(1, int(count)))
    return {"ok": True, "context_id": slot.context_id, "origin": slot.origin, **logs, "error": None, "error_kind": None}


def _logs(slot: Slot, count: int) -> dict[str, list[Any]]:
    entries: dict[str, list[Any]] = {"net": [], "console": []}
    try:
        entries["net"] = tail(_plain(slot.ctx.net_log()), count)
    except Exception:
        pass
    try:
        entries["console"] = tail(_plain(slot.ctx.console_log()), count)
    except Exception:
        pass
    return entries


def _plain(value: Any) -> Any:
    """JSON-safe projection: no NaN/-0 surprises, no live engine handles."""
    if value is None or isinstance(value, (bool, str, int)):
        return value
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            return repr(value)
        return 0 if value == 0 else value
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    return repr(value)


# ── handoff ─────────────────────────────────────────────────────────────────


def to_playwright_cookie(record: Any) -> dict[str, Any]:
    """Firefox reports sameSite "Default"; Playwright only knows the three named values."""
    raw = record if isinstance(record, dict) else getattr(record, "__dict__", {}) or {}
    same_site = {"Strict": "Strict", "Lax": "Lax", "None": "None"}.get(str(raw.get("sameSite")), "Lax")
    expires = raw.get("expires")
    return {
        "name": str(raw.get("name") or ""),
        "value": str(raw.get("value") or ""),
        "domain": str(raw.get("domain") or ""),
        "path": str(raw.get("path") or "/"),
        "expires": float(expires) if isinstance(expires, (int, float)) else -1,
        "httpOnly": bool(raw.get("httpOnly")),
        "secure": bool(raw.get("secure")),
        "sameSite": same_site,
    }


@_with_hint
def handoff(
    url: str | None = None,
    context_id: str | None = None,
    keys: list[str] | None = None,
    max_bytes: int | None = None,
) -> dict[str, Any]:
    cap = int(max_bytes or SETTINGS.max_bytes)
    try:
        slot, _created, problem = _paged(url, context_id, timeout_ms=SETTINGS.default_timeout_ms)
    except ContextError as error:
        return _widen(as_failure(error), **HANDOFF_EMPTY)
    if problem is not None:
        return _widen(problem, **HANDOFF_EMPTY)

    with slot.lock:
        slot.touch()
        try:
            cookies = [_plain(item) for item in slot.ctx.export_cookies()]
            wanted = json.dumps([str(k) for k in keys]) if keys else None
            enumeration = wanted or "Array.from({length: localStorage.length}, (_, i) => localStorage.key(i))"
            expression = (
                "JSON.stringify({origin: location.origin, url: location.href, ua: navigator.userAgent, ls: "
                f"Object.fromEntries({enumeration}.filter((k) => k !== null && localStorage.getItem(k) !== null)"
                ".map((k) => [k, localStorage.getItem(k)]))})"
            )
            page = json.loads(slot.ctx.eval(expression, filename="handoff.js", to_py=True))
        except Exception as error:
            return _widen(as_failure(error), **HANDOFF_EMPTY)

    mapped = [to_playwright_cookie(item) for item in cookies]
    chromium = doctor_module.find_browsers()
    node_playwright = doctor_module.find_node_playwright()
    script_path: str | None = None
    note: str | None = None
    script = _handoff_script(mapped, page.get("ls") or {}, page.get("ua") or "", page.get("url") or "")
    if chromium["found"] and node_playwright["found"]:
        script_path = _write_artifact("handoff.cjs", script, ".cjs")
    else:
        missing = "Chromium" if not chromium["found"] else "the node 'playwright' package"
        note = f"{missing} not found, so no screenshot script was written. Run: npx playwright install chromium"

    summary = (
        f"{len(mapped)} cookie(s), {len(page.get('ls') or {})} local key(s) for {page.get('origin')}"
        + (f"; script: {script_path}" if script_path else "")
        + (f"; {note}" if note else "")
        + " — these values are live credentials: delete them when the task is done"
    )
    text, truncated, _ = clip_text(summary, cap)
    return {
        "ok": True,
        "context_id": slot.context_id,
        "origin": page.get("origin"),
        "url": page.get("url"),
        "user_agent": page.get("ua"),
        "cookies": mapped,
        "local_storage": page.get("ls") or {},
        "script": script if script_path else None,
        "script_path": script_path,
        "chromium_available": bool(chromium["found"]),
        "note": note,
        "text": text,
        "truncated": truncated,
        "error": None,
        "error_kind": None,
    }


def _handoff_script(cookies: list[dict[str, Any]], store: dict[str, str], user_agent: str, url: str) -> str:
    shot = str(Path(SETTINGS.artifacts) / "handoff-shot.png")
    return "\n".join(
        [
            "// Generated by foxfetch handoff. Run with: node <this file>",
            "// PLAYWRIGHT_PATH points at the playwright package when node cannot resolve it.",
            'const { chromium } = require(process.env.PLAYWRIGHT_PATH || "playwright");',
            "",
            "(async () => {",
            '  const browser = await chromium.launch({ channel: "chromium-headless-shell" });',
            "  try {",
            f"    const context = await browser.newContext({{ userAgent: {json.dumps(user_agent)} }});",
            f"    await context.addCookies({json.dumps(cookies)});",
            "    await context.addInitScript(() => {",
            f"      for (const [k, v] of Object.entries({json.dumps(store)})) localStorage.setItem(k, v);",
            "    });",
            "    const page = await context.newPage();",
            f"    await page.goto({json.dumps(url)});",
            f"    await page.screenshot({{ path: {json.dumps(shot)} }});",
            f"    console.log({json.dumps(shot)});",
            "  } finally {",
            "    // Close on every path: a throw here leaves a browser nobody holds.",
            "    await browser.close();",
            "  }",
            "})().catch((error) => { console.error(error); process.exit(1); });",
        ]
    )


def _write_artifact(stem: str, text: str, suffix: str) -> str:
    directory = Path(ensure_artifacts_dir())
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime())
    path = directory / f"{stamp}-{os.getpid()}-{stem if stem.endswith(suffix) else stem + suffix}"
    path.write_text(text, encoding="utf-8")
    prune_artifacts(protect=[str(path)])
    return str(path)


# ── cleanup ─────────────────────────────────────────────────────────────────

TEMP_PATTERNS = (
    "scoped_dir*",
    "HeadlessChrome*",
    "playwright-artifacts-*",
    "playwright_chromiumdev_profile-*",
    "playwright-*",
)


def _sweep_temp() -> dict[str, int]:
    root = Path(os.environ.get("TEMP") or os.environ.get("TMPDIR") or "/tmp")
    removed = freed = 0
    for pattern in TEMP_PATTERNS:
        for match in glob.glob(str(root / pattern)):
            path = Path(match)
            try:
                size = sum(f.stat().st_size for f in path.rglob("*") if f.is_file()) if path.is_dir() else path.stat().st_size
            except OSError:
                size = 0
            try:
                if path.is_dir():
                    shutil.rmtree(path, ignore_errors=False)
                else:
                    path.unlink()
                removed += 1
                freed += size
            except OSError:
                continue
    return {"removed": removed, "freed": freed}


@_with_hint
def cleanup(scope: str = "all", keep: list[str] | None = None) -> dict[str, Any]:
    if scope not in {"artifacts", "contexts", "all"}:
        return failure("scope must be artifacts, contexts or all", kind="env")
    protected = [str(Path(item).expanduser()) for item in (keep or [])]
    artifacts = {"removed": 0, "freed": 0}
    temp = {"removed": 0, "freed": 0}
    closed = 0
    if scope in {"artifacts", "all"}:
        artifacts = purge_artifacts(protect=protected)
        temp = _sweep_temp()
    if scope in {"contexts", "all"}:
        closed = POOL.close_all()
    total_freed = artifacts["freed"] + temp["freed"]
    return {
        "ok": True,
        "scope": scope,
        "removed_files": artifacts["removed"] + temp["removed"],
        "freed_bytes": total_freed,
        "closed_contexts": closed,
        "kept": protected,
        "artifacts_dir": str(SETTINGS.artifacts),
        "error": None,
        "error_kind": None,
    }


@_with_hint
def inventory() -> dict[str, Any]:
    contexts = POOL.inventory()
    return {
        "ok": True,
        "contexts": contexts,
        "count": len(contexts),
        "artifacts": doctor_module.artifacts_status(),
        "error": None,
        "error_kind": None,
    }


@_with_hint
def close(url: str | None = None, context_id: str | None = None) -> dict[str, Any]:
    if context_id:
        closed = 1 if POOL.close(context_id) else 0
    elif url:
        try:
            closed = POOL.close_origin(url)
        except ContextError as error:
            return as_failure(error)
    else:
        closed = POOL.close_all()
    return {"ok": True, "closed": closed, "error": None, "error_kind": None}
