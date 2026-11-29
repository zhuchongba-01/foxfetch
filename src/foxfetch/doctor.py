"""Environment self-check.

Runs at service start and on demand. Every finding carries the command that fixes it,
because the caller is usually an agent that must not guess.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

from .config import SETTINGS

MIN_PYTHON = (3, 10)
MIN_RUYIJS = (0, 4, 5)
RISKY_RUYIJS = (0, 4, 0)  # below this, today's bot checks (DataDome & co.) are not passable


def _version_tuple(text: str) -> tuple[int, ...]:
    parts: list[int] = []
    for chunk in str(text).replace("-", ".").split("."):
        digits = "".join(ch for ch in chunk if ch.isdigit())
        if not digits:
            break
        parts.append(int(digits))
    return tuple(parts)


def _package_version(name: str) -> str | None:
    try:
        from importlib.metadata import version

        return version(name)
    except Exception:
        return None


def playwright_roots() -> list[Path]:
    roots: list[Path] = []
    explicit = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if explicit:
        roots.append(Path(explicit).expanduser())
    if os.name == "nt":
        local = os.environ.get("LOCALAPPDATA")
        if local:
            roots.append(Path(local) / "ms-playwright")
    else:
        roots.append(Path.home() / ".cache" / "ms-playwright")
    return roots


def find_browsers() -> dict[str, Any]:
    """Locate Chromium builds without launching one."""
    found: list[dict[str, str]] = []
    for root in playwright_roots():
        if not root.is_dir():
            continue
        try:
            entries = sorted(p for p in root.iterdir() if p.is_dir())
        except OSError:
            continue
        for entry in entries:
            name = entry.name
            if not name.startswith(("chromium", "chromium_headless_shell")):
                continue
            exe = None
            for candidate in (
                entry / "chrome-headless-shell-win64" / "chrome-headless-shell.exe",
                entry / "chrome-win" / "headless_shell.exe",
                entry / "chrome-win" / "chrome.exe",
                entry / "chrome.exe",
                entry / "chrome-linux" / "headless_shell",
                entry / "chrome-linux" / "chrome",
            ):
                if candidate.is_file():
                    exe = candidate
                    break
            found.append({"build": name, "dir": str(entry), "executable": str(exe) if exe else ""})
    headless = [item for item in found if item["build"].startswith("chromium_headless_shell")]
    picked = (headless or found or [{}])[0]
    return {
        "found": bool(found),
        "builds": found,
        "headless_shell": bool(headless),
        "path": picked.get("executable") or None,
        "roots": [str(p) for p in playwright_roots()],
    }


def node_global_roots() -> list[Path]:
    """Where npm puts global packages, without shelling out to `npm root -g`."""
    roots: list[Path] = []
    if os.name == "nt":
        appdata = os.environ.get("APPDATA")
        if appdata:
            roots.append(Path(appdata) / "npm" / "node_modules")
    else:
        roots.extend([Path("/usr/local/lib/node_modules"), Path("/usr/lib/node_modules"), Path.home() / ".npm-global"])
    return roots


def find_node_playwright() -> dict[str, Any]:
    """Is the `playwright` npm package installed? Pure filesystem check: no subprocesses.

    Spawning `node -e` here used to wedge the MCP server when the call arrived on a worker
    thread, so the probe reads package.json instead.
    """
    node = shutil.which("node")
    candidates: list[Path] = [Path.cwd() / "node_modules" / "playwright", *[root / "playwright" for root in node_global_roots()]]
    for candidate in candidates:
        manifest = candidate / "package.json"
        try:
            if manifest.is_file():
                version = json.loads(manifest.read_text(encoding="utf-8")).get("version")
                return {"found": True, "version": version, "reason": None, "path": str(candidate)}
        except Exception:
            continue
    if not node:
        return {"found": False, "version": None, "reason": "node is not on PATH"}
    return {
        "found": False,
        "version": None,
        "reason": "npm package 'playwright' not found in the local or global node_modules",
    }


def artifacts_status() -> dict[str, Any]:
    directory = SETTINGS.artifacts
    files = 0
    total = 0
    if directory.is_dir():
        for entry in directory.iterdir():
            try:
                if entry.is_file():
                    files += 1
                    total += entry.stat().st_size
            except OSError:
                continue
    return {"dir": str(directory), "files": files, "bytes": total, "ttl_s": SETTINGS.artifact_ttl_seconds}


def doctor() -> dict[str, Any]:
    fixes: list[str] = []
    warnings: list[str] = []

    python_version = ".".join(str(part) for part in sys.version_info[:3])
    python_ok = sys.version_info[:2] >= MIN_PYTHON
    if not python_ok:
        fixes.append(f"install Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]} or newer (running {python_version})")

    ruyijs_version = _package_version("ruyijs")
    ruyijs_tuple = _version_tuple(ruyijs_version) if ruyijs_version else ()
    ruyijs_ok = bool(ruyijs_tuple) and ruyijs_tuple[:2] >= MIN_RUYIJS[:2]
    if not ruyijs_version:
        fixes.append("pip install -U 'ruyijs>=0.4.5'")
    elif ruyijs_tuple and ruyijs_tuple < RISKY_RUYIJS:
        warnings.append(
            f"ruyijs {ruyijs_version} is older than 0.4.0: the Firefox engine, TLS profile and the "
            "DataDome/Kasada fixes landed in 0.4.x. Run: pip install -U ruyijs"
        )
    elif ruyijs_tuple and ruyijs_tuple < MIN_RUYIJS:
        warnings.append(f"ruyijs {ruyijs_version} predates {'.'.join(map(str, MIN_RUYIJS))}; run: pip install -U ruyijs")

    mcp_version = _package_version("mcp")
    mcp_tuple = _version_tuple(mcp_version) if mcp_version else ()
    mcp_ok = bool(mcp_tuple) and 1 <= mcp_tuple[0] < 2
    if not mcp_version:
        fixes.append("pip install 'mcp>=1.30,<2'")
    elif mcp_tuple and mcp_tuple[0] >= 2:
        fixes.append("mcp 2.x renamed FastMCP -> MCPServer; pin 'mcp>=1.30,<2' for this server")

    browsers = find_browsers()
    node_playwright = find_node_playwright()
    if not browsers["found"]:
        warnings.append("no Playwright Chromium found: handoff still exports cookies, but cannot write a screenshot script")
        fixes.append("npx playwright install chromium")
    elif not node_playwright["found"]:
        warnings.append(
            "Chromium builds exist but node cannot require('playwright'): write the screenshot script with "
            "PLAYWRIGHT_PATH pointing at the package"
        )

    payload = {
        "ok": python_ok and ruyijs_ok and mcp_ok,
        "python": {"version": python_version, "ok": python_ok},
        "ruyijs": {"version": ruyijs_version, "ok": ruyijs_ok, "min": ".".join(map(str, MIN_RUYIJS))},
        "mcp": {"version": mcp_version, "ok": mcp_ok, "constraint": ">=1.30,<2"},
        "chromium": browsers,
        "node_playwright": node_playwright,
        "artifacts": artifacts_status(),
        "settings": {
            "home": str(SETTINGS.home),
            "max_contexts": SETTINGS.max_contexts,
            "idle_seconds": SETTINGS.idle_seconds,
            "timeout_ms": SETTINGS.default_timeout_ms,
            "max_bytes": SETTINGS.max_bytes,
        },
        "warnings": warnings,
        "fixes": fixes,
        "error": None,
        "error_kind": None,
    }
    return payload


def main() -> int:
    report = doctor()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
