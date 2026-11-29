"""MCP entry point: stdio server exposing the foxfetch tools.

One service serves every client (Pi, Claude Code, Codex, DSH via its MCP client).
The protocol carries request ids, so a stray line of output can no longer desync a
call — the failure mode the old line-based bridge had to patch around.
"""

from __future__ import annotations

import json
import logging
import sys
from typing import Any

from mcp.server.fastmcp import FastMCP

from . import engine
from .config import SETTINGS
from .contexts import POOL
from .doctor import doctor as run_doctor

INSTRUCTIONS = """Use foxfetch only when a page cannot be read over plain HTTP.

Decision order (cheapest first):
1. Try a plain HTTP request. If the document comes back complete, stop there.
2. If it is blocked or empty, call `probe` — it reports the evidence (status, marker,
   size) and tells you which layer the page needs.
3. `run` executes JavaScript in a real Firefox engine (SpiderMonkey + Necko, no window,
   no renderer) and keeps the page alive between calls on the same origin.
4. `handoff` exports cookies, localStorage and the user agent, and writes a Playwright
   script when Chromium is installed. Use it only when a screenshot or a click is needed.

The engine cannot screenshot, click, scroll or report layout — hand those to Chromium.
Contexts die on idle, on `close`, or when the pool evicts the least recently used one.
Artifacts under FOXFETCH_HOME (default: local app data / foxfetch) hold live credentials:
call `cleanup` after delivering results, and pass `keep` for files the user still needs.
"""

mcp = FastMCP("foxfetch", instructions=INSTRUCTIONS)


def _json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False)


@mcp.tool()
def probe(url: str, timeout_s: float = 15.0) -> str:
    """Check a URL over plain HTTP and say which layer it needs.

    Returns verdict = plain_http | needs_engine | blocked, with the evidence that led
    there (HTTP status, matched bot-check markers, body size, empty mount points).
    Call this before `run`: most pages do not need a browser engine at all.
    """
    from .probe import probe as _probe

    return _json(_probe(url, timeout_s))


@mcp.tool()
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
) -> str:
    """Run JavaScript in a real Firefox engine and return its value.

    Pass `url` to open the page (an existing context for that origin is reused). Omit it
    to keep working in the session's live context. `advance_ms` lets timers, fetch and
    promises settle; `read` is evaluated afterwards and its value is what you get back.
    Variables and the loaded page persist between calls on the same origin, so split a
    multi-step flow instead of writing one huge script.
    """
    return _json(
        engine.run(
            js,
            url=url,
            context_id=context_id,
            advance_ms=advance_ms,
            read=read,
            proxy=proxy,
            fingerprint=fingerprint,
            timeout_ms=timeout_ms,
            max_bytes=max_bytes,
        )
    )


@mcp.tool()
def net(url: str | None = None, context_id: str | None = None, count: int = 50) -> str:
    """Read the request log and console records of a live context, without new requests."""
    return _json(engine.net(url=url, context_id=context_id, count=count))


@mcp.tool()
def handoff(
    url: str | None = None,
    context_id: str | None = None,
    keys: list[str] | None = None,
    max_bytes: int | None = None,
) -> str:
    """Export the context's identity (cookies including HttpOnly, localStorage, UA).

    Writes a ready-to-run Playwright script when Chromium is installed; otherwise it still
    returns the identity and says what is missing. These values are live credentials.
    """
    return _json(engine.handoff(url=url, context_id=context_id, keys=keys, max_bytes=max_bytes))


@mcp.tool()
def close(url: str | None = None, context_id: str | None = None) -> str:
    """Close one context (by id or origin) or every context when neither is given."""
    return _json(engine.close(url=url, context_id=context_id))


@mcp.tool()
def cleanup(scope: str = "all", keep: list[str] | None = None) -> str:
    """Delete the artifacts this run produced and/or close live contexts.

    scope = artifacts | contexts | all. Paths listed in `keep` survive (redirect the
    screenshot or token the user still needs). Also sweeps Playwright and Chromium
    scratch directories left in the temp path.
    """
    return _json(engine.cleanup(scope=scope, keep=keep))


@mcp.tool()
def status() -> str:
    """Report live contexts, artifact usage and the environment check (python, ruyijs, mcp, chromium)."""
    payload = engine.inventory()
    payload["doctor"] = run_doctor()
    return _json(payload)


def _configure_logging() -> None:
    """stdout belongs to the protocol: every log line goes to stderr."""
    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="[foxfetch] %(levelname)s %(message)s")


def main() -> None:
    _configure_logging()
    logging.getLogger("foxfetch").info(
        "starting: contexts=%s idle=%ss artifacts=%s",
        SETTINGS.max_contexts,
        SETTINGS.idle_seconds,
        SETTINGS.artifacts,
    )
    try:
        mcp.run(transport="stdio")
    finally:
        POOL.shutdown()


if __name__ == "__main__":
    main()
