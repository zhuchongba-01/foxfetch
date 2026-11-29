# foxfetch

**普通 HTTP 抓不到的页面，用真 Firefox 引擎跑一遍再读。**

[English](README.md) · [简体中文](README.zh.md)

[![PyPI](https://img.shields.io/pypi/v/foxfetch?logo=pypi&label=PyPI)](https://pypi.org/project/foxfetch/)
[![Python](https://img.shields.io/pypi/pyversions/foxfetch?logo=python&logoColor=white)](https://pypi.org/project/foxfetch/)
[![npm plugin](https://img.shields.io/npm/v/dsh-foxfetch?logo=npm&label=dsh-foxfetch)](https://www.npmjs.com/package/dsh-foxfetch)
[![License](https://img.shields.io/pypi/l/foxfetch)](LICENSE)

`curl` 拿回来 403，无头 Chrome 被指纹识别拦掉。foxfetch 用**真的 Firefox 引擎**（SpiderMonkey
+ Necko，无窗口、不渲染）执行站点自己的 JavaScript，过掉风控，读出只有浏览器才能看到的东西。
需要截图时，把它挣到的身份交给 Chromium。

---

## 30 秒装好

**第 1 步：装服务**（每台机器装一次 —— **所有宿主都要，DSH 也不例外**）

```bash
pip install foxfetch
```

**第 2 步：自检** —— 应该打印 `"ok": true`

```bash
python -m foxfetch doctor
```

**第 3 步：接你的 agent** —— 这一步**各家不一样**，因为它们不在同一个平台上：

```
                        服务（只有一份，大家共用）
                 python -m foxfetch serve   ← pip install foxfetch
                              ▲
              ┌───────────────┴────────────────┐
              │                                │
    MCP 客户端（Pi、Claude Code、      DeepSeek Harness
    Codex、其它）                      （有原生插件机制）
    → 写一段配置指向上面那条命令        → 装一个 npm 插件，插件再转发给上面
              │                                │
    Pi:       pi mcp add foxfetch      cd ~/.dsh/profiles/desktop
              -- python -m foxfetch      pnpm add dsh-foxfetch
              serve                      （再登记到 dsh.profile.bundles）
```

| 你的 agent | 平台 | 你要给它装什么 |
|---|---|---|
| **Pi** | MCP | `pi mcp add foxfetch -- python -m foxfetch serve` |
| **Claude Code** | MCP | `claude mcp add foxfetch -- python -m foxfetch serve` |
| **Codex** | MCP | 在 `~/.codex/config.toml` 加一个 `[mcp_servers.foxfetch]` 表 → [步骤](#codex) |
| **DeepSeek Harness** | **npm 插件** | **装两样**：第 1 步的服务 **加上** `pnpm add dsh-foxfetch` → [步骤](#deepseek-harness) |
| **其它 MCP 客户端** | MCP | `command: python`，`args: ["-m", "foxfetch", "serve"]` |

这张表要这样读：**第 1 步永远要做，第 3 步只是在该宿主上再补它需要的东西。**

- **DSH：装两次。** `pip install foxfetch`（服务）**和** `pnpm add dsh-foxfetch`（插件）。
  插件只是个转发壳，没有服务就起不来 —— 跳过第 1 步会直接报
  `cannot start the Python service`。
- **其它宿主：装一次。** 只要 `pip install foxfetch`。它们的"安装"其实就是写一段配置
  指向 `python -m foxfetch serve`，**不需要额外装包**。

**只有 DSH 的话，两条命令连起来就是全流程：**

```powershell
pip install foxfetch                                      # 1. 服务
cd "$env:USERPROFILE\.dsh\profiles\desktop"
pnpm add dsh-foxfetch                                     # 2. 插件
# 然后把 "dsh-foxfetch" 加进 dsh.profile.bundles，重启 DSH（[详细步骤](#deepseek-harness)）
```

**第 4 步：验证真的通了** —— 让你的 agent 调用

```
foxfetch_run(js="navigator.userAgent", url="https://example.com")
```

答案里必须出现 `Firefox/160.0`。如果出现 `Python-urllib` 或 `HeadlessChrome`，说明 agent
根本没连上引擎 —— 先把这个问题解决，否则后面全是假的。

> **一个宿主只装一个入口。** 同一个 agent 里不要既加 MCP 条目又装 DSH 插件：
> 那样会出现两套同样的 7 个工具（`foxfetch_run` 和 `mcp__foxfetch__run`），模型得靠猜。

---

## 详细安装

### 前置要求

这里涉及**两个平台**，注意区分：

- **服务** —— 一个 Python 包，`pip install foxfetch`，所有宿主共用。
- **宿主入口** —— 各家机制不同：Pi / Claude Code / Codex 是 MCP 配置条目，DSH 是 npm 插件。

- **Python 3.10+** —— 就这一条。Chromium 是可选的（只有截图才需要）。
- 引擎 `ruyijs`（44 MB 的 wheel）会作为依赖自动装上。

`doctor` 报错时，直接跑它给出的命令。实际会遇到的三种：

| `doctor` 说 | 修复 |
|---|---|
| `ruyijs` 缺失或 `< 0.4.5` | `pip install -U "ruyijs>=0.4.5"` |
| `mcp` 是 2.x | `pip install "mcp>=1.30,<2"` —— 2.x 把 `FastMCP` 改名了，本服务 import 不到 |
| `chromium: found: false` | 可选：`npx playwright install chromium` |

**用哪个 Python？** agent 必须启动**和 `pip install` 同一个**解释器：

```powershell
(Get-Command python).Source        # Windows
which python3                      # macOS / Linux
```

```bash
# 如果不是纯 `python`，配置里写绝对路径：
#   "command": "C:/Users/you/AppData/Local/Programs/Python/Python314/python.exe"
```

### Pi

命令行一条搞定：

```bash
pi mcp add foxfetch -- python -m foxfetch serve
```

或者自己写 `~/.pi/agent/mcp.json`：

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

验证：`pi mcp list` → 应该显示 `foxfetch: connected, 7 tools`。
已经在跑的 Pi 会话里，输入 `/reload` 即可加载。

### Claude Code

```bash
claude mcp add foxfetch -- python -m foxfetch serve
claude mcp list
```

### Codex

把这段追加到 `~/.codex/config.toml`，然后重启 Codex：

```toml
[mcp_servers.foxfetch]
command = "python"
args = ["-m", "foxfetch", "serve"]
```

### DeepSeek Harness

DSH 有原生插件机制，所以给它装插件而不是 MCP 条目。插件里**没有任何逻辑** —— 它启动同一个
Python 服务，只负责把结果整理成 DSH 的卡片样式。

> **DSH 要装两样，不是一样**：服务（`pip`，第 1 步）**加上**插件（npm）。
> 插件只是转发壳，没有服务会立刻报 `cannot start the Python service`。

```powershell
# 1. 服务（和别的宿主一样 —— 这步不能跳）
pip install foxfetch

# 2. 插件，装进 DSH 的 profile
cd "$env:USERPROFILE\.dsh\profiles\desktop"
pnpm add dsh-foxfetch

# 3. 登记（保留文件里已有的条目）
$pkg = Get-Content package.json -Raw | ConvertFrom-Json
if ($pkg.dsh.profile.bundles -notcontains "dsh-foxfetch") {
  $pkg.dsh.profile.bundles += "dsh-foxfetch"
}
$pkg | ConvertTo-Json -Depth 20 | Set-Content package.json

# 4. 重启 DSH
```

改完 `package.json` 应该长这样：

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

**`pnpm` 不在 PATH 里？** DSH 自带一份：

```powershell
$dsh  = "$env:USERPROFILE\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies"
$node = Join-Path $dsh "node\bin\node.exe"
$pnpm = Join-Path $dsh "pnpm\bin\pnpm.cjs"
& $node $pnpm add dsh-foxfetch
```

重启 DSH 后工具列表里应该有 `foxfetch_probe`、`foxfetch_run`、`foxfetch_net`、
`foxfetch_handoff`、`foxfetch_close`、`foxfetch_cleanup`、`foxfetch_status` —— 并且**没有**
`mcp__foxfetch__*` 这种重复条目。

### 其它 MCP 客户端

大多数客户端吃同一段 stdio 配置：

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

## 你会得到什么

七个工具：

| 工具 | 作用 |
|---|---|
| `probe` | 判断一个 URL 该走哪一层：`plain_http` / `needs_engine` / `blocked`，**附判据** |
| `run` | 在引擎里执行 JS，返回结果 + console + 请求日志 |
| `net` | 读当前上下文的请求日志和 console，不发新请求 |
| `handoff` | 导出 cookie（含 HttpOnly）、localStorage、UA，并生成 Playwright 脚本 |
| `close` | 关掉某个上下文（按 id 或 origin），或全关 |
| `cleanup` | 删产物、关上下文、扫临时目录 |
| `status` | 活着的上下文、产物占用、环境自检 |

### 用最便宜的那一层

| 情况 | 用什么 |
|---|---|
| 静态 HTML、JSON 接口、RSS | 普通 HTTP —— **别调 foxfetch** |
| 内容要等 JS 跑完才出现 | `run` |
| 403 / Cloudflare / DataDome / Kasada | 先 `probe`，再 `run` |
| 有人需要**看到**页面 | `handoff` → 生成的 Playwright 脚本 |

```
probe("https://shop.example/item")
→ verdict: blocked
  evidence: HTTP 403, DataDome（命中 'datadome'）, 512 字节, 可见文本 0
  suggestion: 用 run —— 引擎的 TLS 与 JS 指纹跟真 Firefox 一致
```

引擎每次开页面要 ~90 MB 内存、~3 秒。如果 `curl` 就能拿到的页面，用它纯属浪费 —— 这就是
`probe` 存在的原因。

### 上下文保持

一个 origin 一个引擎世界，调用之间保持存活，所以多步流程是若干小调用，而不是一个巨型脚本：

```python
run("window.step = 1", url="https://x.test")   # 打开页面
run("window.step + 1")                         # → 2，同一个文档
run("fetch('/api/me').then(r => r.text())",
    advance_ms=800, read="window.__last")      # 带上前面挣到的 cookie
```

上下文会在这些情况下消失：`close`、静默超过 `FOXFETCH_IDLE_SECONDS`（默认 60 秒）、
池子超过 `FOXFETCH_MAX_CONTEXTS`（默认 2 个，淘汰最久未用的）。

---

## 配置项

| 环境变量 | 默认值 | 含义 |
|---|---|---|
| `FOXFETCH_HOME` | `%LOCALAPPDATA%\foxfetch` | 产物目录（凭据会经过它） |
| `FOXFETCH_MAX_CONTEXTS` | 2 | 存活上下文上限，超了淘汰最久未用 |
| `FOXFETCH_IDLE_SECONDS` | 60 | 静默多久杀掉上下文 |
| `FOXFETCH_TIMEOUT_MS` | 30000 | 默认导航预算 |
| `FOXFETCH_MAX_BYTES` | 65536 | 输出上限，超了落盘 |
| `FOXFETCH_ARTIFACT_TTL` | 86400 | 产物自动过期的秒数 |
| `FOXFETCH_ARTIFACT_MAX` | 67108864 | 产物目录字节预算 |
| `FOXFETCH_REMIND_AFTER` | 600 | 超过多少秒开始提醒清理（0 = 关闭） |
| `FOXFETCH_PY` | — | DSH 插件启动用的解释器 |

## 安全

`handoff` 写出的是**活的凭据** —— 包括页面 JS 读不到的 HttpOnly cookie。它们落在
`FOXFETCH_HOME` 下，权限仅本人可读，超过 `FOXFETCH_ARTIFACT_TTL` 自动删除。

每次工具返回都会报告磁盘上还留着什么；某个文件超过 `FOXFETCH_REMIND_AFTER` 后，返回里会多出
一个 `reminder`，叫 agent 调 `cleanup`，并用 `keep=[...]` 保住用户还要看的东西。跑完 cleanup
这个字段立刻消失 —— 所以**残留的提醒就是明确的 bug**，不会静默发生。

## 它不做什么

- 不截图、不点击、不排版 —— 那些交给 Chromium，前提是拿到 `handoff` 导出的身份。
- 不保存会话：每个上下文都是全新的，`close` 之后什么都不剩。
- 不做指纹随机化：随便猜一个和谁都不像的配置，比直接冒充真 Firefox 更容易被识别。

## 开发

```bash
pip install -e '.[dev]'
pytest -q      # 45 个测试，不联网
mypy src       # strict
```

```bash
# github.com:443 被重置但 api.github.com 通的时候，用 API 推送
python tools/push_via_api.py --repo <owner>/<name> --dry-run
```

测试里固化的就是这次重写要防的坑：按字节截断中文出 `�`、URL 尾斜杠比较不匹配、
`sameSite: "Default"` 被 Playwright 拒绝、`cleanup` 只删过期文件、截图抛异常时留下孤儿浏览器。

## 排错

| 症状 | 原因 | 修法 |
|---|---|---|
| `cannot start the Python service`（DSH） | 插件找到了另一个解释器 | 把 `FOXFETCH_PY` 设成绝对路径 |
| `ModuleNotFoundError: mcp.server.fastmcp` | 装了 `mcp` 2.x | `pip install "mcp>=1.30,<2"` |
| `no live context for that origin` | 上下文空闲超时（60 秒）或被淘汰 | 再传一次 `url`，或保留 `context_id` |
| `navigation produced an empty document` | 页面慢，或需要真渲染器 | 调大 `timeout_ms`，或走 `handoff` + Chromium |
| 工具出现两遍 | 同一个宿主装了两个入口 | 删掉一个 |
| `pip install` 下到一半断 | 到 `files.pythonhosted.org` 的网络不稳 | 重试，或 `pip install --proxy http://127.0.0.1:7897 foxfetch` |

## 卸载

```bash
pip uninstall foxfetch
```

产物目录：Windows 是 `%LOCALAPPDATA%\foxfetch`，其他平台是 `~/.local/share/foxfetch`。
然后删掉宿主里的入口 —— `mcpServers` 那段、`[mcp_servers.foxfetch]` 那个表，或者
`dsh-foxfetch` 依赖加 bundles 里那一行。

## 许可

MIT。引擎 `ruyijs` 是另一个项目，AGPL-3.0；foxfetch 只是调用它，不包含任何 ruyijs 代码。
