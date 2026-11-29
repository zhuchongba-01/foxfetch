"""Runtime settings, all overridable by environment variables.

Defaults are deliberately tight: the previous plugin kept four 90 MB contexts alive
for three minutes each, which is a lot of idle RAM for a tool that is used in bursts.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

APP_NAME = "foxfetch"


def _env_int(name: str, default: int, *, low: int, high: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw.strip())
    except ValueError:
        return default
    return max(low, min(high, value))


def default_home() -> Path:
    """Artifact root: local app data, never the installed package directory."""
    override = os.environ.get("FOXFETCH_HOME")
    if override:
        return Path(override).expanduser()
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return Path(base) / APP_NAME
    xdg = os.environ.get("XDG_DATA_HOME")
    return (Path(xdg) if xdg else Path.home() / ".local" / "share") / APP_NAME


@dataclass(frozen=True)
class Settings:
    home: Path = field(default_factory=default_home)
    max_contexts: int = field(default_factory=lambda: _env_int("FOXFETCH_MAX_CONTEXTS", 2, low=1, high=16))
    idle_seconds: int = field(default_factory=lambda: _env_int("FOXFETCH_IDLE_SECONDS", 60, low=5, high=3600))
    default_timeout_ms: int = field(default_factory=lambda: _env_int("FOXFETCH_TIMEOUT_MS", 30_000, low=1_000, high=600_000))
    max_bytes: int = field(default_factory=lambda: _env_int("FOXFETCH_MAX_BYTES", 65_536, low=1_024, high=4 * 1024 * 1024))
    artifact_ttl_seconds: int = field(default_factory=lambda: _env_int("FOXFETCH_ARTIFACT_TTL", 24 * 3600, low=60, high=30 * 24 * 3600))
    artifact_max_bytes: int = field(default_factory=lambda: _env_int("FOXFETCH_ARTIFACT_MAX", 64 * 1024 * 1024, low=1024, high=4 * 1024 * 1024 * 1024))
    # Seconds before a pending artifact starts being mentioned in tool results. 0 disables.
    remind_after_seconds: int = field(default_factory=lambda: _env_int("FOXFETCH_REMIND_AFTER", 600, low=0, high=7 * 24 * 3600))

    @property
    def artifacts(self) -> Path:
        return self.home / "artifacts"


SETTINGS = Settings()
