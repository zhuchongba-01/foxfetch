#!/usr/bin/env node
/**
 * `npx dsh-foxfetch install` — put this plugin into the DSH profile.
 *
 * DSH loads plugins from its profile: a dependency in `package.json` plus a name in
 * `dsh.profile.bundles`. Both are easy to get wrong by hand, and a global install does nothing
 * at all, so this CLI does the two steps itself:
 *
 *   1. run `<pnpm|npm> add dsh-foxfetch` inside the profile
 *   2. write the dependency and the bundle entry into the profile's package.json
 *
 * It never starts DSH: a running harness keeps the old profile in memory.
 */
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const PACKAGE = "dsh-foxfetch";
const BUNDLE = "dsh-foxfetch";

function say(...parts) {
  console.log(...parts);
}

function dshHome() {
  if (process.env.DSH_HOME) return process.env.DSH_HOME;
  return path.join(os.homedir(), ".dsh");
}

function profileDir() {
  return path.join(dshHome(), "profiles", "desktop");
}

/**
 * npm and pnpm are `.CMD` shims on Windows, and Node 24 refuses to spawn those without a
 * shell (CVE-2024-27980), so Windows goes through `cmd /c`. The argument list is a fixed
 * couple of flags — nothing user-supplied is interpolated.
 */
function run(command, args, options = {}) {
  const line = [command, ...args].map((part) => (part.includes(" ") ? `"${part}"` : part)).join(" ");
  const base = { encoding: "utf8", windowsHide: true, ...options };
  if (process.platform !== "win32") return spawnSync(command, args, base);
  return spawnSync(line, { ...base, shell: true });
}

function usable(command) {
  const result = run(command, ["--version"]);
  return result.status === 0;
}

function firstUsable(names) {
  for (const name of names) {
    if (usable(name)) return name;
  }
  return null;
}

/** pnpm on PATH, the copy DSH ships, or npm as a last resort. */
function packageManager() {
  const pnpm = firstUsable(process.platform === "win32" ? ["pnpm.cmd", "pnpm"] : ["pnpm"]);
  if (pnpm) return { command: pnpm, args: ["add", PACKAGE] };

  const runtimes = path.join(dshHome(), "dsh-runtimes");
  if (fs.existsSync(runtimes)) {
    for (const entry of fs.readdirSync(runtimes).sort()) {
      const deps = path.join(runtimes, entry, "dependencies");
      const node = path.join(deps, "node", "bin", process.platform === "win32" ? "node.exe" : "node");
      const pnpmJs = path.join(deps, "pnpm", "bin", "pnpm.cjs");
      if (fs.existsSync(node) && fs.existsSync(pnpmJs)) {
        return { command: node, args: [pnpmJs, "add", PACKAGE] };
      }
    }
  }
  const npm = firstUsable(process.platform === "win32" ? ["npm.cmd", "npm"] : ["npm"]);
  if (npm) return { command: npm, args: ["install", PACKAGE] };
  return null;
}

function readManifest(file) {
  try {
    const data = JSON.parse(fs.readFileSync(file, "utf8"));
    if (!data || typeof data !== "object" || Array.isArray(data)) throw new Error("not an object");
    return data;
  } catch (error) {
    if (error.code === "ENOENT") return {};
    throw new Error(`${file} is not valid JSON: ${error.message}`);
  }
}

function patchManifest(manifest) {
  manifest.dependencies = manifest.dependencies ?? {};
  if (!manifest.dependencies[PACKAGE]) manifest.dependencies[PACKAGE] = "^0.2.1";
  manifest.dsh = manifest.dsh ?? {};
  manifest.dsh.profile = manifest.dsh.profile ?? {};
  manifest.dsh.profile.bundles = manifest.dsh.profile.bundles ?? [];
  if (!manifest.dsh.profile.bundles.includes(BUNDLE)) manifest.dsh.profile.bundles.push(BUNDLE);
  return manifest;
}

function install({ dryRun, skipPackageManager }) {
  const profile = profileDir();
  say("dsh-foxfetch → DSH plugin");
  say(`  profile: ${profile}`);

  if (!fs.existsSync(profile)) {
    console.error(
      "  ✗ that profile does not exist yet.\n" +
        "    Start DSH once (wait for the main window), quit it, then run this again —\n" +
        "    DSH creates profiles/desktop on first launch and would overwrite a hand-made one.",
    );
    return 2;
  }

  const manifestPath = path.join(profile, "package.json");
  const manifest = readManifest(manifestPath);
  const hasDep = Boolean(manifest?.dependencies?.[PACKAGE]);
  const hasBundle = Boolean(manifest?.dsh?.profile?.bundles?.includes(BUNDLE));
  say(`  dependency ${PACKAGE}: ${hasDep ? "already there" : "missing"}`);
  say(`  bundle entry:         ${hasBundle ? "already there" : "missing"}`);

  if (hasDep && hasBundle) {
    say("  ✓ nothing to do; restart DSH if you have not since installing");
    return 0;
  }

  if (!hasDep && !skipPackageManager) {
    const pm = packageManager();
    if (!pm) {
      console.error(
        "  ✗ neither pnpm nor npm was found.\n" +
          `    Install Node.js, then run: pnpm add ${PACKAGE} inside ${profile}`,
      );
      return 3;
    }
    say(`  $ ${[pm.command, ...pm.args].join(" ")}`);
    if (!dryRun) {
      const result = run(pm.command, pm.args, { cwd: profile, stdio: "inherit", encoding: undefined });
      if (result.status !== 0) {
        console.error(`  ✗ package manager exited with ${result.status}`);
        return result.status ?? 1;
      }
    }
  }

  const patched = patchManifest(manifest);
  if (dryRun) {
    say("  would write package.json:");
    say(JSON.stringify(patched, null, 2));
  } else {
    fs.writeFileSync(manifestPath, `${JSON.stringify(patched, null, 2)}\n`, "utf8");
    say(`  ✓ wrote ${path.basename(manifestPath)}`);
  }

  say("");
  say("  next: restart DSH, then ask it for `foxfetch_status`.");
  say("  expected tools: foxfetch_probe, foxfetch_run, foxfetch_net, foxfetch_handoff,");
  say("                  foxfetch_close, foxfetch_cleanup, foxfetch_status");
  say(`  if they do not appear, check that ${path.join(profile, "node_modules", PACKAGE)} exists`);
  return 0;
}

function usage() {
  say("usage: dsh-foxfetch <command> [options]");
  say("");
  say("commands:");
  say("  install        register this plugin in the DSH profile (default)");
  say("  help           show this text");
  say("");
  say("options:");
  say("  --dry-run         show the change without writing anything");
  say("  --skip-pnpm       only patch package.json, do not install the package");
  say("");
  say("The service itself still needs Python:  pip install foxfetch");
}

function main(argv) {
  const [command = "install", ...rest] = argv;
  const options = {
    dryRun: rest.includes("--dry-run"),
    skipPackageManager: rest.includes("--skip-pnpm") || rest.includes("--skip-package-manager"),
  };
  if (command === "help" || rest.includes("--help") || rest.includes("-h")) {
    usage();
    return 0;
  }
  if (command !== "install") {
    say(`unknown command: ${command}`);
    usage();
    return 1;
  }
  try {
    return install(options);
  } catch (error) {
    console.error(`  ✗ ${error instanceof Error ? error.message : error}`);
    return 1;
  }
}

process.exit(main(process.argv.slice(2)));
