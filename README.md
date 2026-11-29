# foxfetch

**Read pages that block plain HTTP — by running them in a real Firefox engine.**

[English](README.md) · [简体中文](README.zh.md)

[![PyPI](https://img.shields.io/pypi/v/foxfetch?logo=pypi&label=PyPI)](https://pypi.org/project/foxfetch/)
[![Python](https://img.shields.io/pypi/pyversions/foxfetch?logo=python&logoColor=white)](https://pypi.org/project/foxfetch/)
[![npm plugin](https://img.shields.io/npm/v/dsh-foxfetch?logo=npm&label=dsh-foxfetch)](https://www.npmjs.com/package/dsh-foxfetch)
[![License](https://img.shields.io/pypi/l/foxfetch)](LICENSE)

`curl` gets a 403. Headless Chrome gets fingerprinted. foxfetch uses a real Firefox engine
(SpiderMonkey + Necko, no window, no renderer) to run the site's own JavaScript, pass the bot
check, and read what only a browser can see. When a screenshot is needed, it hands the identity
it earned to Chromium.

---

## Install in 30 seconds

**1. Install the service** (once per machine — **every host needs this, DSH included**):

```bash
pip install foxfetch
```

**2. Check it** — should print `"ok": true`:

```bash
python -m foxfetch doctor
```

**3. Connect your agent** — this step differs per host, because the hosts live on different
platforms:

```
                        the service (one, shared)
                 python -m foxfetch serve   ← pip install foxfetch
                              ▲
              ┌───────────────┴────────────────┐
              │                                │
   MCP clients (Pi, Claude Code,      DeepSeek Harness
   Codex, anything else)              (native plugin API)
   → a config entry pointing          → an npm plugin that forwards
     at the command above               to the command above
              │                                │
   Pi:        pi mcp add foxfetch     cd ~/.dsh/profiles/desktop
              -- python -m foxfetch     pnpm add dsh-foxfetch
              serve                     (+ add to dsh.profile.bundles)
```

| Your agent | Platform | What you install for it |
|---|---|---|
| **Pi** | MCP | `pi mcp add foxfetch -- python -m foxfetch serve` |
| **Claude Code** | MCP | `claude mcp add foxfetch -- python -m foxfetch serve` |
| **Codex** | MCP | a `[mcp_servers.foxfetch]` table in `~/.codex/config.toml` → [steps](#codex) |
| **DeepSeek Harness** | **npm plugin** | **two things**: the service from step 1 **plus** `pnpm add dsh-foxfetch` → [steps](#deepseek-harness) |
| **Other MCP client** | MCP | `command: python`, `args: ["-m", "foxfetch", "serve"]` |

Read the table as: *step 1 is always required, step 3 adds whatever that host needs on top.*

- DSH: **two** installs — `pip install foxfetch` (the service) **and** `pnpm add dsh-foxfetch`
  (the plugin). The plugin cannot work without the service; it fails with
  `cannot start the Python service` if you skip step 1.
- Everyone else: **one** install — `pip install foxfetch`. Their "install" is just a config
  entry pointing at `python -m foxfetch serve`, no package to add.

**DSH only — the two commands together, in order:**

```powershell
pip install foxfetch                                      # 1. the service
cd "$env:USERPROFILE\.dsh\profiles\desktop"
pnpm add dsh-foxfetch                                     # 2. the plugin
# then add "dsh-foxfetch" to dsh.profile.bundles and restart DSH ([details](#deepseek-harness))
```

**4. Prove it works** — ask your agent:

```
foxfetch_run(js="navigator.userAgent", url="https://example.com")
```

You must see `Firefox/160.0` in the answer. If you see `Python-urllib` or `HeadlessChrome`, the
agent is not talking to the engine — nothing else will work until you fix it.

> **One entry per host.** Never add both an MCP entry and the DSH plugin to the same agent:
> you would get the same seven tools twice (`foxfetch_run` and `mcp__foxfetch__run`).

---

## Detailed install

### Requirements

There are two platforms involved, and it matters:

- **the service** — one Python package, `pip install foxfetch`, shared by every host.
- **the host entry** — a different mechanism per host: an MCP config entry for Pi / Claude
  Code / Codex, an npm plugin for DSH.

- **Python 3.10+** — that is all. Chromium is optional (screenshots only).
- The `ruyijs` engine (44 MB wheel) comes in automatically as a dependency.

If `doctor` reports a problem, run the command it prints. The three that happen:

| `doctor` says | Fix |
|---|---|
| `ruyijs` missing or `< 0.4.5` | `pip install -U "ruyijs>=0.4.5"` |
| `mcp` is 2.x | `pip install "mcp>=1.30,<2"` — 2.x renamed `FastMCP`; this server cannot import it |
| `chromium: found: false` | optional: `npx playwright install chromium` |

**Which Python?** The agent must start the same interpreter that `pip install` used:

```powershell
(Get-Command python).Source        # Windows
which python3                      # macOS / Linux
```

```bash
# If it is not plain `python`, put the absolute path in the config:
#   "command": "C:/Users/you/AppData/Local/Programs/Python/Python314/python.exe"
```

### Pi

`pi mcp add foxfetch -- python -m foxfetch serve`

Or write `~/.pi/agent/mcp.json` yourself:

```json
{
  "mcpServers": {
    "foxfetch": {
      "command": "python",
      "args": ["-m", "foxfetch", "serve"],
      "timeout": 180
    }
  }
}
```

Verify: `pi mcp list` → `foxfetch: connected, 7 tools`.
Inside a running Pi session, `/reload` picks it up.

### Claude Code

`claude mcp add foxfetch -- python -m foxfetch serve`

Verify: `claude mcp list`.

### Codex

Append to `~/.codex/config.toml`, then restart Codex:

```toml
[mcp_servers.foxfetch]
command = "python"
args = ["-m", "foxfetch", "serve"]
```

### DeepSeek Harness

DSH has a native plugin API, so it gets a real plugin instead of an MCP entry. The plugin holds
no logic — it starts the same Python service and reshapes results for the DSH UI.

> **DSH needs two installs, not one:** the service (`pip`, step 1) **and** the plugin (npm).
> The plugin is only a forwarder; without the service it fails immediately with
> `cannot start the Python service`.

```powershell
# 1. service (same as everyone else — do not skip this)
pip install foxfetch

# 2. plugin, into the DSH profile
cd "$env:USERPROFILE\.dsh\profiles\desktop"
pnpm add dsh-foxfetch

# 3. register it (keep the entries already in the file)
$pkg = Get-Content package.json -Raw | ConvertFrom-Json
if ($pkg.dsh.profile.bundles -notcontains "dsh-foxfetch") {
  $pkg.dsh.profile.bundles += "dsh-foxfetch"
}
$pkg | ConvertTo-Json -Depth 20 | Set-Content package.json

# 4. restart DSH
```

The result should look like this:

```json
{
  "name": "dsh-profile-desktop",
  "private": true,
  "dependencies": {
    "dsh-foxfetch": "^0.1.1"
  },
  "dsh": {
    "profile": {
      "bundles": [
        "@deepseek-ai/dsh-base",
        "@deepseek-ai/dsh-web-app",
        "dsh-foxfetch"
      ]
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

After restarting DSH the tool list shows `foxfetch_probe`, `foxfetch_run`, `foxfetch_net`,
`foxfetch_handoff`, `foxfetch_close`, `foxfetch_cleanup`, `foxfetch_status` — and no
`mcp__foxfetch__*` entries.

### Any other MCP client

Most clients take the same stdio block:

```json
{
  "mcpServers": {
    "foxfetch": {
      "command": "python",
      "args": ["-m", "foxfetch", "serve"]
    }
  }
}
```

---

## What you get

Seven tools:

| Tool | What it does |
|---|---|
| `probe` | Classify a URL — `plain_http` / `needs_engine` / `blocked` — with the evidence |
| `run` | Evaluate JavaScript in the engine; returns the value, console and request log |
| `net` | Read the request log and console of a live context |
| `handoff` | Export cookies (incl. HttpOnly), localStorage, UA; write a Playwright script |
| `close` | Close one context (by id or origin) or all of them |
| `cleanup` | Delete artifacts, close contexts, sweep temp scratch dirs |
| `status` | Live contexts, artifact usage, environment check |

### Use the cheapest layer

| Situation | Use |
|---|---|
| Static HTML, JSON endpoints, RSS | plain HTTP — **do not call foxfetch** |
| Content appears only after JS runs | `run` |
| 403 / Cloudflare / DataDome / Kasada | `probe`, then `run` |
| Someone needs to *see* the page | `handoff` → the generated Playwright script |

```
probe("https://shop.example/item")
→ verdict: blocked
  evidence: HTTP 403, DataDome (matched 'datadome'), 512 bytes, 0 visible text
  suggestion: use run — the engine's TLS and JS profile match a real Firefox
```

The engine costs ~90 MB of RAM and ~3 s per open. On a page `curl` could have fetched, that buys
nothing — hence `probe`.

### Contexts

One engine world per origin, kept alive between calls, so a multi-step flow is several small
calls instead of one giant script:

```python
run("window.step = 1", url="https://x.test")   # opens the page
run("window.step + 1")                         # → 2, same document
run("fetch('/api/me').then(r => r.text())",
    advance_ms=800, read="window.__last")      # carries the cookies earned above
```

A context dies on `close`, after `FOXFETCH_IDLE_SECONDS` (default 60) of silence, or when the pool
exceeds `FOXFETCH_MAX_CONTEXTS` (default 2) — least recently used first.

---

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `FOXFETCH_HOME` | `%LOCALAPPDATA%\foxfetch` | Artifact root (credentials pass through it) |
| `FOXFETCH_MAX_CONTEXTS` | 2 | Live contexts before LRU eviction |
| `FOXFETCH_IDLE_SECONDS` | 60 | Silence before a context is killed |
| `FOXFETCH_TIMEOUT_MS` | 30000 | Default navigation budget |
| `FOXFETCH_MAX_BYTES` | 65536 | Output cap before spilling to a file |
| `FOXFETCH_ARTIFACT_TTL` | 86400 | Seconds before an artifact is deleted |
| `FOXFETCH_ARTIFACT_MAX` | 67108864 | Artifact directory byte budget |
| `FOXFETCH_REMIND_AFTER` | 600 | Seconds before responses start reminding about pending artifacts (0 disables) |
| `FOXFETCH_PY` | — | Interpreter the DSH plugin starts |

## Safety

`handoff` writes **live credentials** — cookies including the HttpOnly ones page script cannot
read. They land under `FOXFETCH_HOME`, owner-only, and expire after `FOXFETCH_ARTIFACT_TTL`.

Every tool response reports what is still on disk, and once a file is older than
`FOXFETCH_REMIND_AFTER` the response grows a `reminder` telling the agent to call `cleanup` and to
pass `keep=[...]` for anything the user still needs to look at. The field disappears the moment
cleanup runs, so a stale reminder is a visible bug rather than a silent one.

## What it is not

- Not a screenshot tool, not a clicker, not a layout engine — Chromium does that, once it has the
  identity `handoff` exported.
- Not a session store: every context is fresh, nothing survives `close`.
- Not a fingerprint randomiser: guessing a profile that matches nobody is worse than sending a
  real Firefox.

## Development

```bash
pip install -e '.[dev]'
pytest -q      # 45 tests, no network
mypy src       # strict
```

```bash
# when github.com:443 is reset but api.github.com answers, push through the API
python tools/push_via_api.py --repo <owner>/<name> --dry-run
```

The tests encode the bugs this rewrite exists to prevent: a clip that split UTF-8 sequences, a URL
compare that ignored the trailing slash, `sameSite: "Default"` rejected by Playwright, a `cleanup`
that only deleted expired files, and a runaway browser left behind when the screenshot threw.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `cannot start the Python service` (DSH) | the plugin found a different interpreter | set `FOXFETCH_PY` to the absolute path |
| `ModuleNotFoundError: mcp.server.fastmcp` | `mcp` 2.x installed | `pip install "mcp>=1.30,<2"` |
| `no live context for that origin` | context idled out (60 s) or was evicted | pass `url` again, or keep `context_id` |
| `navigation produced an empty document` | slow page, or one that needs a real renderer | raise `timeout_ms`, or use `handoff` + Chromium |
| tools appear twice | two entries in one host | remove one |
| `pip install` stops mid-download | flaky network to `files.pythonhosted.org` | retry, or `pip install --proxy http://127.0.0.1:7897 foxfetch` |

## Uninstall

```bash
pip uninstall foxfetch
```

Artifacts: `%LOCALAPPDATA%\foxfetch` (Windows) or `~/.local/share/foxfetch`. Then delete the host
entry — the `mcpServers` block, the `[mcp_servers.foxfetch]` table, or the `dsh-foxfetch`
dependency plus its bundle line.

## Licence

MIT. The engine (`ruyijs`) is a separate project under AGPL-3.0; foxfetch only calls it — no
ruyijs code is bundled.
