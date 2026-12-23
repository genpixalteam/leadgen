import { spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const rootDir = path.resolve(__dirname, "..");
const backendDir = path.join(rootDir, "backend");
const venvPython = path.join(
  rootDir,
  ".venv",
  process.platform === "win32" ? "Scripts\\python.exe" : "bin/python"
);
const pythonExe = fs.existsSync(venvPython) ? venvPython : "python";
const viteBin = path.join(__dirname, "node_modules", "vite", "bin", "vite.js");
const isPreview = process.argv.includes("--preview");
const isBackendOnly = process.argv.includes("--backend");
const isSeed = process.argv.includes("--seed");

if (isSeed) {
  const extraArgs = process.argv.slice(2).filter((a) => a !== "--seed");
  const proc = spawn(pythonExe, ["-m", "backend.storage.seed_user", ...extraArgs], {
    cwd: rootDir,
    stdio: "inherit",
  });
  proc.on("exit", (code) => process.exit(code ?? 0));
}

let apiProc = null;
let viteProc = null;
let restarting = false;
let shuttingDown = false;
let debounceTimer = null;

function startApi() {
  if (shuttingDown) return;
  apiProc = spawn(pythonExe, ["-m", "backend.api.server"], {
    cwd: rootDir,
    stdio: "inherit",
  });
  apiProc.on("exit", (code) => {
    apiProc = null;
    if (restarting) {
      restarting = false;
      startApi();
    } else if (!shuttingDown && code !== 0 && code !== null) {
      console.error(`[dev:all] Backend exited with code ${code}. Waiting for .py change to restart...`);
    }
  });
}

function restartApi(reason) {
  if (shuttingDown) return;
  console.log(`\n[dev:all] ${reason} -> restarting backend...`);
  if (!apiProc) {
    startApi();
    return;
  }
  restarting = true;
  apiProc.kill();
}

function startVite() {
  const viteArgs = isPreview ? [viteBin, "preview", "--port", "5173"] : [viteBin];
  viteProc = spawn(process.execPath, viteArgs, {
    cwd: __dirname,
    stdio: "inherit",
    env: { ...process.env, LEADGEN_MANAGED_API: "1" },
  });
  viteProc.on("exit", (code) => {
    if (!shuttingDown) {
      shutdown(code ?? 0);
    }
  });
}

function shutdown(exitCode = 0) {
  if (shuttingDown) return;
  shuttingDown = true;
  if (debounceTimer) clearTimeout(debounceTimer);
  if (apiProc) apiProc.kill();
  if (viteProc) viteProc.kill();
  process.exit(exitCode);
}

process.on("SIGINT", () => shutdown(0));
process.on("SIGTERM", () => shutdown(0));

if (!isSeed) {
  if (!isPreview && !isBackendOnly) {
    const watchTarget = fs.existsSync(backendDir) ? backendDir : rootDir;
    const seenMtimes = new Map();

    fs.watch(watchTarget, { recursive: true, persistent: true }, (_event, filename) => {
      if (!filename || !filename.endsWith(".py") || filename.includes("__pycache__")) return;
      const fullPath = path.join(watchTarget, filename);
      let mtimeMs = 0;
      try {
        mtimeMs = fs.statSync(fullPath).mtimeMs;
      } catch {
        return;
      }
      if (seenMtimes.get(fullPath) === mtimeMs) return;
      seenMtimes.set(fullPath, mtimeMs);
      if (debounceTimer) clearTimeout(debounceTimer);
      debounceTimer = setTimeout(() => {
        restartApi(`Detected change in ${filename}`);
      }, 400);
    });
  }

  startApi();
  if (!isBackendOnly) {
    startVite();
  }
}
