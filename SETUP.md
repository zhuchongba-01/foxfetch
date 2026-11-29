# SETUP — instructions for the agent doing the install

This file is written for an **agent executing an installation on a new machine**. Work through
the steps in order; each one has an acceptance check. If a check fails, take its failure branch
instead of moving on.

For a human reading this, use [README.md](README.md) (简体中文, the default) or [README.en.md](README.en.md) (English): same steps, written as copy-paste per host.

After this document, the machine must be able to: run a site's own JavaScript in a real Firefox
engine, and hand that identity to Chromium for a screenshot.

---

## 0. Detect the hosts — do not ask the user

The user does not know which entry to install, and guessing is worse than detecting. Run the
checks and record the answers:

```powershell
[ordered]@{
  dsh    = (Get-Command dsh -ErrorAction SilentlyContinue) -or (Test-Path "$env:USERPROFILE\.dsh") -or
           (Test-Path "$env:ProgramFiles\Deepseek Harness\DeepSeek Harness.exe")
  pi     = (Get-Command pi -ErrorAction SilentlyContinue) -or (Test-Path "$env:USERPROFILE\.pi\agent")
  claude = (Get-Command claude -ErrorAction SilentlyContinue) -or (Test-Path "$env:USERPROFILE\.claude")
  codex  = (Get-Command codex -ErrorAction SilentlyContinue) -or (Test-Path "$env:USERPROFILE\.codex\config.toml")
  other  = $false   # opencode, gemini, zcode, workbuddy …: check their own config dirs
}
```

`~/.dsh` existing is enough to call DSH present — the harness may be installed anywhere, and the
profile directory under it is what the plugin needs.

```bash
# same thing on Linux/macOS
{ command -v dsh >/dev/null || [ -d ~/.dsh ]; } && echo dsh
command -v pi >/dev/null && test -d ~/.pi/agent && echo pi
command -v claude >/dev/null && test -d ~/.claude && echo claude
test -f ~/.codex/config.toml && echo codex
```

## 1. Install the service (always, exactly once)

```bash
pip install foxfetch
python -m foxfetch doctor
```

**Acceptance:** `python -m foxfetch doctor` exits 0 and prints `"ok": true`.
`warnings` may mention Chromium — that is not fatal.

**Failure branches:**

| Doctor says | Do |
|---|---|
| `ruyijs` missing or < 0.4.5 | `pip install -U 'ruyijs>=0.4.5'` |
| `mcp` >= 2.x | `pip install 'mcp>=1.30,<2'` — 2.x renamed `FastMCP` and this server will not import |
| Chromium not found | optional: `npx playwright install chromium`. Skip unless the user needs screenshots |

Never edit the package to work around a version: fix the environment.

## 2. Choose one entry **per host** — not one entry overall

A machine may run several hosts. Install each host's best entry; never install two entries
**into the same host**.

| Detected host | Install | Why |
|---|---|---|
| **dsh** | the plugin in `dsh/` | DSH has a native plugin API: typed tool cards, parameter rendering, no name collisions |
| **pi** | `mcpServers` entry in `~/.pi/agent/mcp.json` | Pi speaks MCP |
| **claude** | `claude mcp add foxfetch -- python -m foxfetch serve` | Claude Code speaks MCP |
| **codex** | `[mcp_servers.foxfetch]` in `~/.codex/config.toml` | Codex speaks MCP |
| **other** | print the config snippet `{"command":"python","args":["-m","foxfetch","serve"]}` for the user to paste | no universal registry |

### The one hard rule

> **One entry per host.** A host with both the plugin and an MCP entry exposes the same seven
> tools twice (`foxfetch_run` and `mcp__foxfetch__run`), and the model has to guess.

Before installing, check for an existing entry and remove it:

```bash
# Pi
python - <<'PY'
import json, pathlib
p = pathlib.Path.home() / ".pi/agent/mcp.json"
print(json.loads(p.read_text()) if p.exists() else "no pi config")
PY

# Claude
claude mcp list

# DSH: a plugin listed in the profile's package.json dsh.profile.bundles
python - <<'PY'
import json, pathlib
p = pathlib.Path.home() / ".dsh/profiles/desktop/package.json"
print(json.loads(p.read_text()).get("dsh", {}) if p.exists() else "no dsh profile")
PY
```

## 3. Host: DSH (native plugin)

The plugin is a thin forwarder: it starts `python -m foxfetch serve` once and reshapes results
for the DSH UI. No logic lives in JavaScript — upgrading `foxfetch` on PyPI upgrades what the
plugin can do. It is published as `dsh-foxfetch` on npm.

```powershell
$profile = "$env:USERPROFILE\.dsh\profiles\desktop"

# 1. install the plugin from npm (no clone, versioned, updatable)
Push-Location $profile
pnpm add dsh-foxfetch
Pop-Location

# 2. register the bundle (keep the existing entries)
$pkg = Get-Content "$profile\package.json" -Raw | ConvertFrom-Json
if ($pkg.dsh.profile.bundles -notcontains "dsh-foxfetch") {
  $pkg.dsh.profile.bundles += "dsh-foxfetch"
}
$pkg | ConvertTo-Json -Depth 20 | Set-Content "$profile\package.json"
```

`pnpm` ships inside DSH; if it is not on PATH use the bundled one:

```powershell
$dsh = "$env:USERPROFILE\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies"
$node = Join-Path $dsh "node\bin\node.exe"
$pnpm = Join-Path $dsh "pnpm\bin\pnpm.cjs"
& $node $pnpm add dsh-foxfetch
```

**Working on the plugin itself?** Link a clone instead of the published version:

```powershell
git clone https://github.com/zhuchongba-01/foxfetch "$env:USERPROFILE\.dsh\plugins\dsh-foxfetch"
# in the profile's package.json dependencies:
#   "dsh-foxfetch": "link:C:/Users/<you>/.dsh/plugins/dsh-foxfetch"
```

**Acceptance:** after restarting DSH, the tool list shows `foxfetch_probe`, `foxfetch_run`,
`foxfetch_net`, `foxfetch_handoff`, `foxfetch_close`, `foxfetch_cleanup`, `foxfetch_status` —
and **no** `mcp__foxfetch__*` entries.

## 4. Host: MCP clients

```json
{
  "mcpServers": {
    "foxfetch": {
      "command": "python",
      "args": ["-m", "foxfetch", "serve"],
      "description": "Firefox-engine page fetching: pass bot checks, run the page's own JS, hand identity to Chromium."
    }
  }
}
```

Use the **absolute** interpreter path when several Pythons exist:

```powershell
(Get-Command python).Source
```

**Acceptance:** the client lists `foxfetch` with 7 tools. In Pi that is `pi mcp list`.

## 5. Final check — from the host, not from a shell

Ask the host to call `foxfetch_status`. It must return `ok: true` and name the ruyijs version.
Then run the one end-to-end call that proves the wiring:

```
foxfetch_run(js="navigator.userAgent", url="https://example.com")
```

**Acceptance:** the result contains `Firefox/160.0` (or whatever the installed ruyijs reports).
A user agent that says `Python-urllib` or `HeadlessChrome` means the call did not reach the
engine — fix that before reporting success.

Then close what you opened:

```
foxfetch_cleanup(scope="all")
```

The response no longer carries `artifacts_pending` once cleanup ran; if it still does, cleanup
did not fully succeed — read `removed_files` and retry before reporting success.

---

## Failure handling

| Symptom | Cause | Fix |
|---|---|---|
| `cannot start the Python service` | `pip install` went to a different interpreter | set `FOXFETCH_PY` to the absolute path used by `pip` |
| `ModuleNotFoundError: mcp.server.fastmcp` | `mcp` 2.x installed | `pip install 'mcp>=1.30,<2'` |
| `no live context for that origin` | the context idled out or was evicted | pass `url` again |
| `navigation produced an empty document` | the page needs longer, or a real browser | raise `timeout_ms`, or use `handoff` + Chromium |
| tools appear twice | two entries in one host | remove one (step 2) |

## Cleanup after the install

Delete anything the install created outside the package and the host config: cloned repos in a
temp path, `pip` build directories, downloaded browsers you decided against. The service keeps
nothing in the plugin directory.
