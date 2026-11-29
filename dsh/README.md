# dsh-foxfetch

DeepSeek Harness plugin for **[foxfetch](https://pypi.org/project/foxfetch/)** — read a page
through a real Firefox engine when plain HTTP is not enough.

This package is only the DSH entry point (about 350 lines of JavaScript). It holds **no
logic**: it starts `python -m foxfetch serve` once and forwards every tool call over the
Model Context Protocol, reshaping the result for the DSH UI.

## Install

```bash
pip install foxfetch            # the service: this is where the logic lives
pnpm add dsh-foxfetch      # this plugin, inside your DSH profile
```

Register the bundle in `~/.dsh/profiles/desktop/package.json`:

```json
{
  "dependencies": { "dsh-foxfetch": "^0.1.0" },
  "dsh": { "profile": { "bundles": ["@deepseek-ai/dsh-base", "@deepseek-ai/dsh-web-app", "dsh-foxfetch"] } }
}
```

Then restart DSH. Six tools appear:

| Tool | Use |
|---|---|
| `foxfetch_probe` | Decide between plain HTTP, engine, or "blocked" — with evidence |
| `foxfetch_run` | Run the page's own JavaScript in the engine |
| `foxfetch_net` | Read the request log and console of a live context |
| `foxfetch_handoff` | Export cookies/localStorage/UA and write a Playwright screenshot script |
| `foxfetch_close` | Close a context (or all of them) |
| `foxfetch_cleanup` | Delete artifacts, close contexts, sweep temp scratch dirs |
| `foxfetch_status` | Live contexts, artifact usage, environment check |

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
