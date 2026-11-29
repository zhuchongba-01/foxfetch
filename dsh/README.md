# dsh-foxfetch

DeepSeek Harness plugin for **[foxfetch](https://pypi.org/project/foxfetch/)** — read a page
through a real Firefox engine when plain HTTP is not enough.

This package is only the DSH entry point (about 350 lines of JavaScript). It holds **no
logic**: it starts `python -m foxfetch serve` once and forwards every tool call over the
Model Context Protocol, reshaping the result for the DSH UI.

## Install

```bash
pip install foxfetch            # the service — all the logic lives in Python
```

Then, inside your DSH profile:

```powershell
cd "$env:USERPROFILE\.dsh\profiles\desktop"
pnpm add dsh-foxfetch
```

Add the bundle to `~/.dsh/profiles/desktop/package.json` and restart DSH:

```json
{
  "dsh": {
    "profile": {
      "bundles": ["@deepseek-ai/dsh-base", "@deepseek-ai/dsh-web-app", "dsh-foxfetch"]
    }
  }
}
```

`pnpm` not on PATH? DSH ships its own:

```powershell
$dsh  = "$env:USERPROFILE\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies"
$node = Join-Path $dsh "node\bin\node.exe"
$pnpm = Join-Path $dsh "pnpm\bin\pnpm.cjs"
& $node $pnpm add dsh-foxfetch
```

Restart DSH and the tools appear: `foxfetch_probe`, `foxfetch_run`, `foxfetch_net`,
`foxfetch_handoff`, `foxfetch_close`, `foxfetch_cleanup`, `foxfetch_status`.

Verify from the host, not a shell:

```
foxfetch_run(js="navigator.userAgent", url="https://example.com")
→ Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:160.0) Gecko/20100101 Firefox/160.0
```

`Python-urllib` or `HeadlessChrome` there means the call never reached the engine.

## Do not install twice

Install **either** this plugin **or** an MCP entry for the same service — never both. Two
entries expose the same seven tools twice (`foxfetch_run` and `mcp__foxfetch__run`) and the
model has to guess which one to call.

For Pi, Claude Code, Codex and other MCP clients, configure the service directly instead:

```json
{ "mcpServers": { "foxfetch": { "command": "python", "args": ["-m", "foxfetch", "serve"] } } }
```

## Requirements

- Python 3.10+ with `foxfetch` installed (`pip install foxfetch`)
- `FOXFETCH_PY` when several interpreters exist and `python` is not the right one
- Chromium via Playwright only if you need screenshots: `npx playwright install chromium`

`foxfetch_status` reports which of these are missing.

## Licence

MIT. The engine (`ruyijs`) is a separate AGPL-3.0 project that foxfetch calls.
