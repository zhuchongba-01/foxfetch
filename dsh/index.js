/**
 * DSH entry point for foxfetch.
 *
 * This file holds no logic: every tool forwards to the Python service (`python -m foxfetch
 * serve`) over the Model Context Protocol, and only reshapes the result for the DSH UI.
 * One long-lived child process per host, so contexts persist between calls exactly as they
 * do for the MCP clients that connect directly.
 *
 * Install this *or* the MCP entry, never both: two entries would expose the same tools
 * twice and the model would have to guess which one to call.
 */
import { spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { fileURLToPath } from "node:url";

export const name = "tool-foxfetch";
export const inject = ["tools"];

const HERE = path.dirname(fileURLToPath(import.meta.url));
const CLIENT_INFO = { name: "foxfetch-dsh", version: "0.1.0" };
const PROTOCOL_VERSION = "2025-06-18";
const CALL_TIMEOUT_MS = 180_000;
const START_TIMEOUT_MS = 60_000;

/** @type {{child: import("node:child_process").ChildProcess, ready: Promise<void> | null, pending: Map<number, any>, nextId: number, buffer: string, stderr: string} | null} */
let service = null;

// ── host resolution ─────────────────────────────────────────────────────────

/** Resolve `defineTool` without depending on one local layout. */
async function loadDefineTool() {
  const tries = [
    "@deepseek-ai/dsh-tools",
    ...candidateHostPackages("dsh-tools").map((file) => pathToFileURL(file).href),
  ];
  const failures = [];
  for (const spec of tries) {
    try {
      const mod = await import(spec);
      if (typeof mod.defineTool === "function") return mod.defineTool;
      failures.push(`${spec}: no defineTool export`);
    } catch (error) {
      failures.push(`${spec}: ${error?.message ?? error}`);
    }
  }
  throw new Error(`foxfetch: cannot load @deepseek-ai/dsh-tools\n${failures.join("\n")}`);
}

function candidateHostPackages(pkg) {
  const roots = [];
  if (process.env.DSH_APP_DIR) roots.push(path.join(process.env.DSH_APP_DIR, "node_modules", "@deepseek-ai"));
  if (process.resourcesPath) roots.push(path.join(process.resourcesPath, "app", "dsh", "node_modules", "@deepseek-ai"));
  const exeDir = path.dirname(process.execPath ?? "");
  roots.push(path.join(exeDir, "resources", "app", "dsh", "node_modules", "@deepseek-ai"));
  roots.push(path.join(exeDir, "..", "resources", "app", "dsh", "node_modules", "@deepseek-ai"));
  return roots.map((root) => path.join(root, pkg, "lib", "index.js")).filter((file) => {
    try { return fs.existsSync(file); } catch { return false; }
  });
}

// ── python service ──────────────────────────────────────────────────────────

/** Candidate interpreters, most specific first. Same list the old plugin used. */
function pythonCandidates() {
  const list = [];
  if (process.env.FOXFETCH_PY) list.push(process.env.FOXFETCH_PY);
  list.push("python.exe", "python", "py");
  const bases = [
    path.join(os.homedir(), "AppData", "Local", "Programs", "Python"),
    "C:\\Python",
    process.env.ProgramFiles ? path.join(process.env.ProgramFiles, "Python") : null,
  ];
  for (const base of bases) {
    if (!base) continue;
    try {
      for (const entry of fs.readdirSync(base)) {
        if (!/^Python3\d+$/i.test(entry)) continue;
        const exe = path.join(base, entry, "python.exe");
        if (fs.existsSync(exe)) list.push(exe);
      }
    } catch { /* directory absent */ }
  }
  return [...new Set(list.filter(Boolean))];
}

function spawnService() {
  const errors = [];
  for (const candidate of pythonCandidates()) {
    const args = candidate === "py" ? ["-3", "-m", "foxfetch", "serve"] : ["-m", "foxfetch", "serve"];
    try {
      const child = spawn(candidate, args, {
        stdio: ["pipe", "pipe", "pipe"],
        windowsHide: true,
        env: { ...process.env, PYTHONIOENCODING: "utf-8", PYTHONUNBUFFERED: "1" },
      });
      if (child.pid) {
        return { child, ready: null, pending: new Map(), nextId: 1, buffer: "", stderr: "", candidate };
      }
    } catch (error) {
      errors.push(`${candidate}: ${error?.message ?? error}`);
    }
  }
  throw new Error(
    `foxfetch: cannot start the Python service (tried ${pythonCandidates().join(", ")}). ` +
      `Install it with: pip install foxfetch  ·  ${errors.join("; ")}`,
  );
}

function ensureService() {
  if (service?.child && service.child.exitCode === null) return service;
  const started = spawnService();
  service = started;

  started.child.stdout.setEncoding("utf8");
  started.child.stdout.on("data", (chunk) => {
    started.buffer += chunk;
    let cut;
    while ((cut = started.buffer.indexOf("\n")) >= 0) {
      const line = started.buffer.slice(0, cut).trim();
      started.buffer = started.buffer.slice(cut + 1);
      if (!line) continue;
      let message;
      try { message = JSON.parse(line); } catch { continue; } // engine progress lines are not JSON
      const waiter = started.pending.get(message.id);
      if (!waiter) continue;
      started.pending.delete(message.id);
      clearTimeout(waiter.timer);
      if (message.error) waiter.reject(new Error(message.error?.message ?? "MCP error"));
      else waiter.resolve(message.result);
    }
  });

  started.child.stderr.setEncoding("utf8");
  started.child.stderr.on("data", (chunk) => {
    started.stderr = (started.stderr + chunk).slice(-8192);
  });

  started.child.on("exit", (code) => {
    const reason = started.stderr.trim() || `foxfetch service exited (${code})`;
    for (const waiter of started.pending.values()) {
      clearTimeout(waiter.timer);
      waiter.reject(new Error(reason));
    }
    started.pending.clear();
    if (service?.child === started.child) service = null;
  });

  started.ready = rpc(started, "initialize", {
    protocolVersion: PROTOCOL_VERSION,
    capabilities: {},
    clientInfo: CLIENT_INFO,
  }).then(() => {
    notify(started, "notifications/initialized", {});
  });
  return started;
}

function notify(instance, method, params) {
  instance.child.stdin.write(`${JSON.stringify({ jsonrpc: "2.0", method, params })}\n`);
}

function rpc(instance, method, params, timeoutMs = START_TIMEOUT_MS) {
  return new Promise((resolve, reject) => {
    const id = instance.nextId++;
    const timer = setTimeout(() => {
      instance.pending.delete(id);
      reject(new Error(`foxfetch ${method} timed out after ${timeoutMs} ms`));
    }, timeoutMs);
    timer.unref?.();
    instance.pending.set(id, { resolve, reject, timer });
    instance.child.stdin.write(`${JSON.stringify({ jsonrpc: "2.0", id, method, params })}\n`);
  });
}

/** Call one MCP tool and return its parsed JSON payload. */
async function callTool(tool, args) {
  const instance = ensureService();
  if (instance.ready) await instance.ready;
  const result = await rpc(instance, "tools/call", { name: tool, arguments: args }, CALL_TIMEOUT_MS);
  const text = (result?.content ?? []).filter((part) => part?.type === "text").map((part) => part.text).join("");
  if (result?.isError) return { ok: false, error: text || "tool failed", error_kind: "internal" };
  try {
    return JSON.parse(text);
  } catch {
    return { ok: true, text, error: null, error_kind: null };
  }
}

function failure(error) {
  return { ok: false, error: error instanceof Error ? error.message : String(error), error_kind: "env" };
}

const describe = (extra) =>
  "Fetch a page through a real Firefox engine (no window, no renderer) when plain HTTP is not enough. "
  + "It cannot screenshot, click, scroll or report layout — use handoff for that. "
  + extra;

// ── tools ───────────────────────────────────────────────────────────────────

const defineTool = await loadDefineTool();

export function apply(ctx) {
  ctx.tools.register(defineTool({
    name: "foxfetch_probe",
    description:
      "Check a URL over plain HTTP and decide which layer it needs (plain_http / needs_engine / blocked) "
      + "with the evidence: status, matched bot-check markers, body size. Call this before foxfetch_run.",
    parameters: {
      url: { type: "string", required: true, description: "Absolute http(s) URL to check." },
      timeout_s: { type: "number", description: "Request timeout in seconds, default 15." },
    },
    output: { schema: { type: "object", additionalProperties: true, properties: { ok: { type: "boolean", required: true } } },
      render: (_args, value) => [{
        type: "text",
        text: value.ok
          ? `probe: ${value.verdict} (HTTP ${value.status ?? "?"}, ${value.elapsed_ms} ms)\n${value.suggestion}${
              (value.evidence ?? []).map((item) => `\n· ${item.detail}`).join("")}`
          : `probe failed: ${value.error}`,
      }] },
    async execute(args) {
      try { return await callTool("probe", args); } catch (error) { return failure(error); }
    },
    presentCall: (args) => ({ card: "generic", title: `foxfetch probe · ${args.url}`, kind: "other" }),
  }));

  ctx.tools.register(defineTool({
    name: "foxfetch_run",
    description: describe(
      "Runs the page's own JavaScript and returns its value. Pass url to open the page; omit it to stay in "
      + "the live context of that origin (variables and the document persist between calls). "
      + "Use advance_ms to let timers/fetch settle, and read to evaluate afterwards.",
    ),
    parameters: {
      js: { type: "string", required: true, description: "JavaScript to evaluate; its value is returned." },
      url: { type: "string", description: "Navigate here first. Reuse the same origin to keep the page alive." },
      context_id: { type: "string", description: "Explicit context id from a previous call." },
      advance_ms: { type: "number", description: "Milliseconds of event-loop advancement after the eval." },
      read: { type: "string", description: "Expression evaluated after advance_ms whose value wins." },
      proxy: { type: "string", description: "Proxy for a new context: http://, https:// or socks5://." },
      fingerprint: { type: "object", additionalProperties: true, description: "Fingerprint profile for a new context." },
      timeout_ms: { type: "number", description: "Navigation budget, default 30000." },
      max_bytes: { type: "number", description: "Byte cap for the returned text, default 65536." },
    },
    output: { schema: { type: "object", additionalProperties: true, properties: { ok: { type: "boolean", required: true } } },
      render: (_args, value) => [{
        type: "text",
        text: value.ok
          ? `foxfetch ok · ${value.context_id}\n${String(value.text ?? "").slice(0, 400)}${
              value.spilled_to ? `\n[full output: ${value.spilled_to}]` : ""}`
          : `foxfetch failed (${value.error_kind ?? "error"}): ${value.error}`,
      }] },
    async execute(args) {
      try { return await callTool("run", args); } catch (error) { return failure(error); }
    },
    presentCall: (args) => ({ card: "generic", title: `foxfetch run · ${args.url ?? "live context"}`, kind: "other", rawInput: args.js }),
  }));

  ctx.tools.register(defineTool({
    name: "foxfetch_net",
    description: "Read the request log and console records of a live context without issuing new requests.",
    parameters: {
      url: { type: "string", description: "Any URL on the target origin." },
      context_id: { type: "string", description: "Explicit context id." },
      count: { type: "number", description: "How many newest records, default 50." },
    },
    output: { schema: { type: "object", additionalProperties: true, properties: { ok: { type: "boolean", required: true } } },
      render: (_args, value) => [{
        type: "text",
        text: value.ok ? `${(value.net ?? []).length} requests, ${(value.console ?? []).length} console records` : `foxfetch net failed: ${value.error}`,
      }] },
    async execute(args) {
      try { return await callTool("net", args); } catch (error) { return failure(error); }
    },
  }));

  ctx.tools.register(defineTool({
    name: "foxfetch_handoff",
    description: describe(
      "Exports the context's identity — cookies (including HttpOnly), localStorage and user agent — and writes a "
      + "Playwright script that installs them and screenshots the page. Use it after the site is cleared in this "
      + "context so a Chromium that would be blocked can finish the job. The values are live credentials.",
    ),
    parameters: {
      url: { type: "string", description: "Any URL on the target origin." },
      context_id: { type: "string", description: "Explicit context id." },
      keys: { type: "array", description: "localStorage keys to carry; omit for every key." },
      max_bytes: { type: "number", description: "Byte cap for the summary, default 65536." },
    },
    output: { schema: { type: "object", additionalProperties: true, properties: { ok: { type: "boolean", required: true } } },
      render: (_args, value) => [{
        type: "text",
        text: value.ok ? value.text ?? "handoff ready" : `handoff failed: ${value.error}`,
      }] },
    async execute(args) {
      try { return await callTool("handoff", args); } catch (error) { return failure(error); }
    },
    presentCall: (args) => ({ card: "generic", title: `foxfetch handoff · ${args.url ?? "live context"}`, kind: "other" }),
  }));

  ctx.tools.register(defineTool({
    name: "foxfetch_cleanup",
    description:
      "Delete the artifacts this run produced and/or close live contexts. Pass keep=[paths] for files the user "
      + "still needs. Also sweeps Playwright/Chromium scratch directories from the temp path.",
    parameters: {
      scope: { type: "string", description: "artifacts, contexts or all. Default all." },
      keep: { type: "array", description: "Artifact paths to keep." },
    },
    output: { schema: { type: "object", additionalProperties: true, properties: { ok: { type: "boolean", required: true } } },
      render: (_args, value) => [{
        type: "text",
        text: value.ok
          ? `removed ${value.removed_files} file(s), freed ${value.freed_bytes} bytes, closed ${value.closed_contexts} context(s)`
          : `cleanup failed: ${value.error}`,
      }] },
    async execute(args) {
      try { return await callTool("cleanup", args); } catch (error) { return failure(error); }
    },
  }));

  ctx.tools.register(defineTool({
    name: "foxfetch_status",
    description: "Report live contexts, artifact usage and the environment check (python, ruyijs, mcp, chromium).",
    parameters: {},
    output: { schema: { type: "object", additionalProperties: true, properties: { ok: { type: "boolean", required: true } } },
      render: (_args, value) => {
        if (!value.ok) return [{ type: "text", text: `status failed: ${value.error}` }];
        const doctor = value.doctor ?? {};
        return [{
          type: "text",
          text: `contexts: ${value.count}\npython ${doctor.python?.version} · ruyijs ${doctor.ruyijs?.version} · mcp ${doctor.mcp?.version}\n`
            + `chromium: ${doctor.chromium?.found ? "yes" : "no"} · artifacts: ${value.artifacts?.files} file(s)\n`
            + (doctor.warnings ?? []).map((w) => `warn: ${w}`).join("\n"),
        }];
      } },
    async execute() {
      try { return await callTool("status", {}); } catch (error) { return failure(error); }
    },
  }));

  ctx.on("dispose", () => {
    if (!service) return;
    try { service.child.stdin.end(); } catch { /* already gone */ }
    const dying = service;
    service = null;
    const timer = setTimeout(() => { try { dying.child.kill(); } catch { /* gone */ } }, 800);
    timer.unref?.();
  });
}
