"""Command line: `foxfetch` starts the MCP server, subcommands are diagnostics."""

from __future__ import annotations

import argparse
import json
import sys

from . import engine
from .config import SETTINGS
from .doctor import doctor as run_doctor


def _print(payload: object) -> None:
    stream = sys.stdout
    reconfigure = getattr(stream, "reconfigure", None)  # a cp936 console mangles UTF-8 JSON
    if reconfigure is not None:
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="foxfetch", description="Firefox-engine page fetching for AI agents")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("serve", help="start the MCP stdio server (default)")
    dsh_parser = sub.add_parser("dsh-install", help="install the DSH plugin into the DSH profile")
    dsh_parser.add_argument("--dry-run", action="store_true", help="show the change without writing")
    dsh_parser.add_argument("--skip-pnpm", action="store_true", help="only patch package.json")
    sub.add_parser("doctor", help="check python, ruyijs, mcp, chromium and artifact usage")
    sub.add_parser("status", help="list live contexts and artifact usage")

    probe_parser = sub.add_parser("probe", help="check whether a URL needs a browser engine")
    probe_parser.add_argument("url")
    probe_parser.add_argument("--timeout", type=float, default=15.0)

    run_parser = sub.add_parser("run", help="evaluate JavaScript in the engine")
    run_parser.add_argument("js")
    run_parser.add_argument("--url")
    run_parser.add_argument("--advance", type=int, dest="advance_ms")
    run_parser.add_argument("--read")
    run_parser.add_argument("--timeout", type=int, dest="timeout_ms")

    cleanup_parser = sub.add_parser("cleanup", help="delete artifacts and close contexts")
    cleanup_parser.add_argument("--scope", default="all", choices=["artifacts", "contexts", "all"])
    cleanup_parser.add_argument("--keep", action="append", default=[])

    args = parser.parse_args(argv)
    command = args.command or "serve"

    if command == "serve":
        from .server import main as serve

        serve()
        return 0
    if command == "dsh-install":
        from .dsh_install import install

        return install(dry_run=args.dry_run, skip_pnpm=args.skip_pnpm)
    if command == "doctor":
        report = run_doctor()
        _print(report)
        return 0 if report["ok"] else 1
    if command == "status":
        _print(engine.inventory())
        return 0
    if command == "probe":
        from .probe import probe as run_probe

        _print(run_probe(args.url, args.timeout))
        return 0
    if command == "run":
        _print(engine.run(args.js, url=args.url, advance_ms=args.advance_ms, read=args.read, timeout_ms=args.timeout_ms))
        return 0
    if command == "cleanup":
        _print(engine.cleanup(scope=args.scope, keep=args.keep))
        return 0

    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
