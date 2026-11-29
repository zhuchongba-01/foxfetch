# Install

> The same content lives in [README.md](README.md) (简体中文, the default) and
> [README.en.md](README.en.md) (English), which is what most people want. This file is the longer reference: it keeps the
> doctor output, the interpreter-path note and the troubleshooting table in one place.

Two pieces, always two:

| Piece | What it is | Where it comes from |
|---|---|---|
| **the service** | all the logic — 7 tools over MCP | `pip install foxfetch` |
| **a host entry** | how your agent finds the service | one config file per agent host |

The service is the same for every host. Only the wiring differs.

> **One entry per host.** Never register both the DSH plugin and an MCP entry in the same
> host: you would expose the same seven tools twice (`foxfetch_run` and
> `mcp__foxfetch__run`) and the model would have to guess.

---

## Step 1 — install the service (once per machine)

**Windows (PowerShell):**

```powershell
python -m pip install --upgrade foxfetch
python -m foxfetch doctor
```

**macOS / Linux:**

```bash
python3 -m pip install --upgrade foxfetch
python3 -m foxfetch doctor
```

`doctor` prints a JSON report and exits non-zero when something required is missing. Success
looks like this (abridged — the real report also lists Chromium builds, Playwright, the artifact
directory and the active settings):

```
{
  "ok": true,
  "python":   { "version": "3.14.6", "ok": true },
  "ruyijs":   { "version": "0.4.5",  "ok": true, "min": "0.4.5" },
  "mcp":      { "version": "1.30.0", "ok": true, "constraint": ">=1.30,<2" },
  "chromium": { "found": true, "path": "…/chrome-headless-shell.exe" },
  "warnings": [],
  "fixes":    []
}
```

If `ok` is `false`, run the commands in `fixes` and re-run `doctor`. Three matter:

| Report says | Run this |
|---|---|
| `ruyijs` missing or < 0.4.5 | `python -m pip install -U "ruyijs>=0.4.5"` |
| `mcp` version is 2.x | `python -m pip install "mcp>=1.30,<2"` — 2.x renamed `FastMCP` and this server cannot import it |
| `chromium: found: false` | optional — `npx playwright install chromium`, only needed for screenshots |

**Note the interpreter path.** Every host entry below needs to start the *same* Python that
`pip install` used. Find it once:

```powershell
(Get-Command python).Source
# C:\Users\you\AppData\Local\Programs\Python\Python314\python.exe
```

```bash
which python3
```

If you have several Pythons, use that absolute path in the config instead of plain `python`.

---

## Step 2 — wire one host

Pick the row that matches the agent you actually use.

### Pi

Config file: `~/.pi/agent/mcp.json` (create it if absent):

```json
{
  "mcpServers": {
    "foxfetch": {
      "command": "python",
      "args": ["-m", "foxfetch", "serve"],
      "description": "Firefox-engine page fetching: pass bot checks, run the page's own JS, hand identity to Chromium.",
      "timeout": 180
    }
  }
}
```

Or from the shell, which writes the same file:

```bash
pi mcp add foxfetch -- python -m foxfetch serve
```

Verify:

```bash
pi mcp list
# foxfetch: connected, 7 tools
```

### Claude Code

```bash
claude mcp add foxfetch -- python -m foxfetch serve
claude mcp list
```

### Codex

Append to `~/.codex/config.toml`:

```toml
[mcp_servers.foxfetch]
command = "python"
args = ["-m", "foxfetch", "serve"]
```

Restart Codex, then ask it for its tool list.

### DeepSeek Harness (DSH)

DSH has a native plugin API, and the plugin is published on npm. It holds **no logic** — it
starts the service once and reshapes results for the DSH UI.

```powershell
pip install foxfetch        # the service (step 1, if not done yet)
foxfetch dsh-install        # the plugin, and the two JSON lines it needs
```

`foxfetch dsh-install` locates the profile (honours `DSH_HOME`), runs
`pnpm add dsh-foxfetch` (falling back to the pnpm bundled with DSH, then to `npm install`), and
writes the dependency plus the bundle entry into `package.json`. `--dry-run` shows the change
without writing anything, `--skip-pnpm` only patches the JSON.

The resulting `~/.dsh/profiles/desktop/package.json`:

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

**No profile directory yet?** Start DSH once, quit it, then run the command — the profile is
created on first launch and a hand-made one would be overwritten.

Doing it by hand instead (any package manager):

```powershell
$profile = "$env:USERPROFILE\.dsh\profiles\desktop"
Push-Location $profile
pnpm add dsh-foxfetch
Pop-Location
# then add "dsh-foxfetch" to dsh.profile.bundles by hand and restart DSH
```

**Editing the plugin itself?** Link a checkout instead of the published package — replace the
dependency with `"dsh-foxfetch": "link:C:/Users/<you>/foxfetch/dsh"` after cloning the repo.

### Anything else (opencode, gemini, zcode, custom)

Most clients take a stdio server entry. The two values they all need:

```
command: python        (or the absolute path from step 1)
args:    ["-m", "foxfetch", "serve"]
```

---

## Step 3 — prove it works

Ask the host (not a shell) to run these two calls:

```
foxfetch_status
→ ok: true, ruyijs 0.4.5, chromium: yes
```

```
foxfetch_run(js="navigator.userAgent", url="https://example.com")
→ "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:160.0) Gecko/20100101 Firefox/160.0"
```

A user agent that says `Python-urllib` or `HeadlessChrome` means the call never reached the
engine — fix that before trusting any other result.

Finally, close what you opened:

```
foxfetch_cleanup(scope="all")
```

---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `cannot start the Python service` (DSH plugin) | the plugin found a different interpreter | set `FOXFETCH_PY` to the absolute path from step 1 |
| `ModuleNotFoundError: mcp.server.fastmcp` | `mcp` 2.x installed | `pip install "mcp>=1.30,<2"` |
| `no live context for that origin` | the context idled out (60 s) or was evicted | pass `url` again, or hold `context_id` from the previous call |
| `navigation produced an empty document` | slow page, or one that needs a real renderer | raise `timeout_ms`, or use `handoff` + Chromium |
| tools appear twice | two entries in one host | remove one — see the note at the top |
| `doctor` says chromium missing | Playwright browsers not installed | `npx playwright install chromium` (optional) |

## Uninstall

```bash
pip uninstall foxfetch
rm -rf "$HOME/.local/share/foxfetch"     # artifacts; %LOCALAPPDATA%\foxfetch on Windows
```

Then remove the host entry (the `mcpServers` block, the `[mcp_servers.foxfetch]` table, or the
`dsh-foxfetch` dependency + bundle line).
