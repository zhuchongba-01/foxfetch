# dsh-foxfetch

DeepSeek Harness plugin for **[foxfetch](https://pypi.org/project/foxfetch/)** — read a page
through a real Firefox engine when plain HTTP is not enough.

This package is only the DSH entry point (about 350 lines of JavaScript). It holds **no
logic**: it starts `python -m foxfetch serve` once and forwards every tool call over the
Model Context Protocol, reshaping the result for the DSH UI.

## Install

One command, no hand-edited JSON:

```bash
pip install foxfetch          # the Python service (required)
npx dsh-foxfetch install      # registers this plugin in the DSH profile
```

`npx dsh-foxfetch install` finds `~/.dsh/profiles/desktop` (honours `DSH_HOME`), runs
`pnpm add dsh-foxfetch` (falls back to the pnpm bundled with DSH, then `npm install`), and writes
both `dependencies.dsh-foxfetch` and the `dsh.profile.bundles` entry. Options:

| Flag | Effect |
|---|---|
| `--dry-run` | print the change, write nothing |
| `--skip-pnpm` | only patch `package.json` |

Then **restart DSH**. The CLI never starts it: a running harness keeps the old profile in memory.

The tool list should show `foxfetch_probe`, `foxfetch_run`, `foxfetch_net`, `foxfetch_handoff`,
`foxfetch_close`, `foxfetch_cleanup`, `foxfetch_status` — and no `mcp__foxfetch__*` duplicates.

Verify from the host, not a shell:

```
foxfetch_run(js="navigator.userAgent", url="https://example.com")
→ Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:160.0) Gecko/20100101 Firefox/160.0
```

`Python-urllib` or `HeadlessChrome` there means the call never reached the engine.

### By hand

```powershell
cd "$env:USERPROFILE\.dsh\profiles\desktop"
pnpm add dsh-foxfetch
```

Then add `"dsh-foxfetch"` to `dsh.profile.bundles` in that folder's `package.json`.

**Working on the plugin itself?** Link a checkout instead:

```powershell
git clone https://github.com/zhuchongba-01/foxfetch "$env:USERPROFILE\.dsh\plugins\dsh-foxfetch"
# in the profile's package.json: "dsh-foxfetch": "link:C:/Users/<you>/.dsh/plugins/dsh-foxfetch"
```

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
