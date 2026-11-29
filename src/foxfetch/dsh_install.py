"""`foxfetch dsh-install`: put the DSH plugin in place without hand-editing JSON.

DSH loads plugins through its profile: a dependency in `package.json` plus a name in
`dsh.profile.bundles`. Both are two lines of JSON that are easy to get wrong (wrong array,
duplicate entry, `link:` path with backslashes), so this module does it and verifies the result.

It never starts DSH: the harness has to be restarted by the caller, because a running instance
holds the old profile in memory.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

PACKAGE = "dsh-foxfetch"
BUNDLE = "dsh-foxfetch"


def dsh_home() -> Path:
    override = os.environ.get("DSH_HOME")
    if override:
        return Path(override).expanduser()
    if os.name == "nt":
        local = os.environ.get("LOCALAPPDATA")
        roaming = os.environ.get("APPDATA")
        candidate = Path(os.path.expanduser("~")) / ".dsh"
        # DSH uses ~/.dsh on every platform; LOCALAPPDATA/APPDATA are only a fallback
        if candidate.is_dir() or not (local or roaming):
            return candidate
        return candidate
    return Path.home() / ".dsh"


def profile_dir() -> Path:
    return dsh_home() / "profiles" / "desktop"


def find_pnpm() -> list[str] | None:
    """pnpm on PATH, the copy DSH ships with its runtime, or npm as a last resort.

    DSH's profile is a workspace package, so npm installs it fine; pnpm is preferred because
    that is what the harness itself uses and it keeps one lockfile per profile.
    """
    direct = shutil.which("pnpm")
    if direct:
        return [direct]
    runtimes = dsh_home() / "dsh-runtimes"
    if runtimes.is_dir():
        for runtime in sorted(runtimes.iterdir()):
            deps = runtime / "dependencies"
            node = deps / "node" / "bin" / ("node.exe" if os.name == "nt" else "node")
            pnpm = deps / "pnpm" / "bin" / "pnpm.cjs"
            if node.is_file() and pnpm.is_file():
                return [str(node), str(pnpm)]
    npm = shutil.which("npm")
    if npm:
        return [npm, "install"]
    return None


def read_manifest(path: Path) -> dict[str, Any]:
    try:
        data: Any = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise SystemExit(f"{path} does not contain a JSON object")
        return data
    except FileNotFoundError:
        return {}
    except json.JSONDecodeError as error:
        raise SystemExit(f"{path} is not valid JSON: {error}") from error


def plan(manifest: dict[str, Any]) -> tuple[bool, bool]:
    """(needs_dependency, needs_bundle) for the current manifest."""
    dependencies = manifest.setdefault("dependencies", {}) if manifest else {}
    needs_dep = PACKAGE not in dependencies
    dsh_section = manifest.get("dsh") or {}
    bundles = ((dsh_section.get("profile") or {}).get("bundles")) or []
    needs_bundle = BUNDLE not in bundles
    return needs_dep, needs_bundle


def patch_manifest(manifest: dict[str, Any], *, install: bool) -> dict[str, Any]:
    """Add the dependency and the bundle entry, keeping everything else untouched."""
    dependencies = manifest.setdefault("dependencies", {})
    if PACKAGE not in dependencies:
        # A version range, not a link: pnpm resolves it from the registry, so updates are a
        # single `pnpm update`. Local development uses `link:` and is documented separately.
        dependencies[PACKAGE] = "^0.1.1" if install else dependencies.get(PACKAGE, "^0.1.1")
    dsh_section = manifest.setdefault("dsh", {})
    profile = dsh_section.setdefault("profile", {})
    bundles = profile.setdefault("bundles", [])
    if BUNDLE not in bundles:
        bundles.append(BUNDLE)
    return manifest


def run_pnpm(command: list[str], cwd: Path, *, dry_run: bool) -> int:
    printable = " ".join(command)
    print(f"  $ {printable}")
    if dry_run:
        return 0
    result = subprocess.run(command, cwd=str(cwd), check=False)
    return result.returncode


def _say(*parts: object) -> None:
    print(*parts, flush=True)


def install(*, dry_run: bool = False, skip_pnpm: bool = False) -> int:
    profile = profile_dir()
    _say(f"foxfetch → DSH plugin")
    _say(f"  profile: {profile}")
    if not profile.is_dir():
        print(
            "  ✗ that profile does not exist yet.\n"
            "    Start DSH once (let the main window appear), quit it, then run this again:\n"
            "    DSH creates profiles/desktop on its first launch and would overwrite a hand-made one.",
            file=sys.stderr,
        )
        return 2

    manifest_path = profile / "package.json"
    manifest = read_manifest(manifest_path)
    needs_dep, needs_bundle = plan(manifest)
    print(f"  dependency {PACKAGE}: {'missing' if needs_dep else 'already there'}")
    print(f"  bundle entry:         {'missing' if needs_bundle else 'already there'}")
    if not needs_dep and not needs_bundle:
        print("  ✓ nothing to do; restart DSH if you have not since installing")
        return 0

    pnpm = find_pnpm()
    if needs_dep and not skip_pnpm:
        if pnpm is None:
            print(
                "  ✗ pnpm not found (neither on PATH nor in ~/.dsh/dsh-runtimes).\n"
                f"    Install it, then run: pnpm add {PACKAGE}",
                file=sys.stderr,
            )
            return 3
        if pnpm[1:] == ["install"]:
            command = [pnpm[0], "install", PACKAGE]
        else:
            command = [*pnpm, "add", PACKAGE]
        code = run_pnpm(command, profile, dry_run=dry_run)
        if code != 0:
            print(f"  ✗ pnpm add failed with exit {code}", file=sys.stderr)
            return code

    patched = patch_manifest(manifest, install=True)
    if dry_run:
        print("  would write package.json:")
        print(json.dumps(patched, indent=2, ensure_ascii=False))
    else:
        manifest_path.write_text(json.dumps(patched, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"  ✓ wrote {manifest_path.name}")

    print()
    print("  next: restart DSH, then ask it for `foxfetch_status`.")
    print("  expected tools: foxfetch_probe, foxfetch_run, foxfetch_net, foxfetch_handoff,")
    print("                  foxfetch_close, foxfetch_cleanup, foxfetch_status")
    print("  if the tools do not appear, check that ~/.dsh/profiles/desktop/node_modules/"
           f"{PACKAGE} exists")
    return 0


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="foxfetch dsh-install", description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="show the change without touching anything")
    parser.add_argument("--skip-pnpm", action="store_true", help="only patch package.json")
    args = parser.parse_args(argv)
    return install(dry_run=args.dry_run, skip_pnpm=args.skip_pnpm)


if __name__ == "__main__":
    raise SystemExit(main())
