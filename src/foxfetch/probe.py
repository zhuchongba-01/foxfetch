"""Decide whether a page needs a browser engine at all.

The expensive path exists to defeat bot checks. Reaching for it on a page that answers
a plain request is pure waste: 90 MB of RAM and ~3 s of engine time to read a static
document. `probe` answers the question with evidence, so the caller picks a layer from
facts instead of a hunch.
"""

from __future__ import annotations

import html
import re
import ssl
import time
import urllib.error
import urllib.request
from typing import Any

READ_CAP = 262_144  # 256 KiB is enough to tell a document from a challenge page
TEXT_MIN_CHARS = 120  # visible text below this is a stub, not a document
UA = "foxfetch-probe/0.1 (+plain http check)"
DEFAULT_TIMEOUT_S = 15.0

# Substrings that only show up on an interstitial or a bot check.
BLOCK_MARKERS: tuple[tuple[str, str], ...] = (
    ("cf-chl", "Cloudflare challenge"),
    ("challenge-platform", "Cloudflare challenge platform"),
    ("cf_chl_opt", "Cloudflare challenge options"),
    ("_incapsula_resource", "Imperva/Incapsula"),
    ("datadome", "DataDome"),
    ("px-captcha", "PerimeterX"),
    ("kasada", "Kasada"),
    ("_abck", "Akamai Bot Manager"),
    ("perimeterx", "PerimeterX"),
    ("just a moment", "Cloudflare 'Just a moment' interstitial"),
    ("attention required", "Cloudflare block page"),
    ("verify you are human", "human verification wall"),
    ("enable javascript and cookies to continue", "JS/cookie wall"),
    ("unusual traffic", "rate-limit or bot wall"),
    ("access denied", "access denied page"),
)

BLOCK_STATUS = {401, 403, 407, 429, 451, 503}

# Empty mount points that a framework fills in later.
SKELETON_PATTERN = re.compile(
    r"<div[^>]+id=[\"'](?:root|app|__next|__nuxt|__layout)[\"'][^>]*>\s*</div>",
    re.IGNORECASE,
)
NOSCRIPT_PATTERN = re.compile(r"<noscript[^>]*>(.*?)</noscript>", re.IGNORECASE | re.DOTALL)
SCRIPT_STYLE = re.compile(r"<(script|style)\b[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)
TAG = re.compile(r"<[^>]+>")
TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)


def _text_of(body: str) -> str:
    stripped = SCRIPT_STYLE.sub(" ", body)
    return html.unescape(TAG.sub(" ", stripped)).strip()


def _title_of(body: str) -> str:
    match = TITLE.search(body)
    return html.unescape(match.group(1)).strip()[:200] if match else ""


def probe(url: str, timeout_s: float = DEFAULT_TIMEOUT_S) -> dict[str, Any]:
    """Fetch `url` over plain HTTP and classify what came back."""
    started = time.monotonic()
    evidence: list[dict[str, str]] = []
    request = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,*/*"})
    context = ssl.create_default_context()
    status: int | None = None
    body = ""
    content_type = ""
    final_url = url
    capped = False
    error: str | None = None

    try:
        with urllib.request.urlopen(request, timeout=timeout_s, context=context) as response:
            status = response.status
            final_url = response.geturl()
            content_type = response.headers.get("Content-Type", "")
            raw = response.read(READ_CAP)
            capped = len(raw) >= READ_CAP
            body = raw.decode(response.headers.get_content_charset() or "utf-8", "replace")
    except urllib.error.HTTPError as http_error:
        status = http_error.code
        final_url = http_error.geturl() or url
        content_type = http_error.headers.get("Content-Type", "") if http_error.headers else ""
        try:
            body = http_error.read(READ_CAP).decode("utf-8", "replace")
        except Exception:
            body = ""
    except Exception as exc:  # DNS, TLS, refused, timeout
        error = f"{type(exc).__name__}: {exc}"

    elapsed_ms = int((time.monotonic() - started) * 1000)
    text = _text_of(body)
    lowered = body.lower()

    if error is not None:
        evidence.append({"kind": "transport", "detail": error})
        return _verdict(
            "blocked",
            status,
            evidence,
            "请求本身没成功（网络/证书/超时）。先确认地址可用；若是被墙或被拦，用 run 走引擎。",
            final_url,
            elapsed_ms,
            len(body),
        )

    if status in BLOCK_STATUS:
        evidence.append({"kind": "status", "detail": f"HTTP {status}"})
    for needle, label in BLOCK_MARKERS:
        if needle in lowered:
            evidence.append({"kind": "marker", "detail": f"{label}（命中 {needle!r}）"})

    for match in NOSCRIPT_PATTERN.findall(body)[:2]:
        hint = _text_of(match)
        if len(hint) > 40:
            evidence.append({"kind": "noscript", "detail": hint[:120]})

    if SKELETON_PATTERN.search(body):
        evidence.append({"kind": "skeleton", "detail": "页面只有一个空的挂载点（<div id=\"root|app\"></div>）"})

    if capped:
        evidence.append({"kind": "size", "detail": f"正文超过 {READ_CAP} 字节，已截断读取"})
    evidence.append({"kind": "size", "detail": f"{len(body)} 字节，其中可见文本 {len(text)} 字符"})

    has_block = any(item["kind"] in {"status", "marker"} for item in evidence)
    thin = len(text) < TEXT_MIN_CHARS and not capped
    skeleton = any(item["kind"] == "skeleton" for item in evidence)

    if has_block:
        return _verdict(
            "blocked",
            status,
            evidence,
            "被反爬或风控拦住了，普通 HTTP 拿不到内容。用 run：引擎的 TLS 与 JS 指纹跟真 Firefox 一致。",
            final_url,
            elapsed_ms,
            len(body),
        )
    if thin or skeleton or any(item["kind"] == "noscript" for item in evidence):
        return _verdict(
            "needs_engine",
            status,
            evidence,
            "响应正常但内容要等页面脚本填充。用 run 执行站点自己的 JS 后再读 DOM。",
            final_url,
            elapsed_ms,
            len(body),
        )
    return _verdict(
        "plain_http",
        status,
        evidence,
        "普通 HTTP 已经拿到完整正文，不需要引擎。直接用 fetch/curl 更快更省。",
        final_url,
        elapsed_ms,
        len(body),
    )


def _verdict(
    verdict: str,
    status: int | None,
    evidence: list[dict[str, str]],
    suggestion: str,
    final_url: str,
    elapsed_ms: int,
    size: int,
) -> dict[str, Any]:
    return {
        "ok": True,
        "verdict": verdict,
        "status": status,
        "url": final_url,
        "bytes": size,
        "elapsed_ms": elapsed_ms,
        "evidence": evidence,
        "suggestion": suggestion,
        "error": None,
        "error_kind": None,
    }
