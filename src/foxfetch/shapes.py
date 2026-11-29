"""Value shaping shared by every tool: clipping, artifact spill, uniform failures.

The clip path is byte-budgeted but never splits a UTF-8 sequence. The previous
implementation sliced the encoded bytes and decoded the fragment, which turned any
truncated Chinese text into a trailing U+FFFD replacement character.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Iterable

from .config import SETTINGS

ERROR_KINDS = ("js", "timeout", "nav", "env", "context", "protocol", "internal")


def dumps(value: Any) -> str:
    """JSON text for a value that may hold non-serialisable leaves."""
    try:
        return json.dumps(value, ensure_ascii=False, default=lambda o: repr(o))
    except (TypeError, ValueError):
        return repr(value)


def as_text(value: Any) -> str:
    return value if isinstance(value, str) else dumps(value)


def clip_text(text: str, max_bytes: int) -> tuple[str, bool, int]:
    """Cut `text` to at most `max_bytes` UTF-8 bytes on a character boundary.

    Returns (text, truncated, original_bytes). Decoding from the raw prefix with
    `errors="ignore"` drops the partial trailing sequence instead of emitting U+FFFD.
    """
    raw = text.encode("utf-8")
    if len(raw) <= max_bytes:
        return text, False, len(raw)
    cut = raw[:max_bytes].decode("utf-8", "ignore")
    return cut, True, len(raw)


def tail(items: Iterable[Any] | None, count: int) -> list[Any]:
    if not isinstance(items, (list, tuple)):
        return []
    return list(items[-count:]) if count > 0 else []


def ensure_artifacts_dir() -> Path:
    path = SETTINGS.artifacts
    path.mkdir(parents=True, exist_ok=True)
    _restrict(path)
    return path


def _restrict(path: Path) -> None:
    """Best-effort: owner-only. Credentials pass through these files."""
    try:
        if os.name == "nt":
            # Windows inherits the user profile ACL; the explicit icacls call keeps
            # Administrators/System but removes inherited broader grants.
            import subprocess

            subprocess.run(
                ["icacls", str(path), "/inheritance:r", "/grant:r", f"{os.environ.get('USERNAME')}:(OI)(CI)F"],
                capture_output=True,
                timeout=10,
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        else:
            os.chmod(path, 0o700)
    except Exception:
        pass


def spill(label: str, text: str) -> str:
    """Write oversize output to an artifact file and return its path."""
    directory = ensure_artifacts_dir()
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime())
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in label)[:40]
    path = directory / f"{stamp}-{os.getpid()}-{safe}.txt"
    path.write_text(text, encoding="utf-8")
    prune_artifacts()
    return str(path)


def prune_artifacts(protect: Iterable[str] = ()) -> dict[str, int]:
    """Drop artifacts past their TTL, then the oldest until the byte budget fits."""
    directory = SETTINGS.artifacts
    if not directory.is_dir():
        return {"removed": 0, "freed": 0}
    keep = {os.path.abspath(p) for p in protect}
    cutoff = time.time() - SETTINGS.artifact_ttl_seconds
    entries: list[tuple[float, int, str]] = []
    removed = freed = 0
    for entry in directory.iterdir():
        try:
            if not entry.is_file():
                continue
            stat = entry.stat()
        except OSError:
            continue
        absolute = os.path.abspath(entry)
        if absolute in keep:
            continue
        if stat.st_mtime < cutoff:
            try:
                entry.unlink()
                removed += 1
                freed += stat.st_size
                continue
            except OSError:
                continue
        entries.append((stat.st_mtime, stat.st_size, str(entry)))

    total = sum(size for _, size, _ in entries) + freed
    if total <= SETTINGS.artifact_max_bytes:
        return {"removed": removed, "freed": freed}
    for _, size, path in sorted(entries):
        if total <= SETTINGS.artifact_max_bytes:
            break
        try:
            os.unlink(path)
            removed += 1
            freed += size
            total -= size
        except OSError:
            continue
    return {"removed": removed, "freed": freed}


def purge_artifacts(protect: Iterable[str] = ()) -> dict[str, int]:
    """Delete every artifact except the protected ones, regardless of age.

    `prune_artifacts` enforces a policy (TTL, byte budget); this is the explicit "I am done"
    call, so a file written a minute ago is removed too — that is the whole point of cleanup.
    """
    directory = SETTINGS.artifacts
    keep = {os.path.abspath(p) for p in protect}
    removed = freed = 0
    if not directory.is_dir():
        return {"removed": 0, "freed": 0}
    for entry in directory.iterdir():
        try:
            if not entry.is_file() or os.path.abspath(entry) in keep:
                continue
            size = entry.stat().st_size
        except OSError:
            continue
        try:
            entry.unlink()
            removed += 1
            freed += size
        except OSError:
            continue
    return {"removed": removed, "freed": freed}


def failure(message: str, *, kind: str = "internal", **extra: Any) -> dict[str, Any]:
    """Uniform failure payload, so an agent can branch on `error_kind` alone."""
    payload: dict[str, Any] = {
        "ok": False,
        "error": message,
        "error_kind": kind if kind in ERROR_KINDS else "internal",
        "text": "",
    }
    payload.update(extra)
    return payload
