#!/usr/bin/env node
// One command to run Oddity:  node start.js
//
// 1. creates a Python virtual environment in .venv (first run only)
// 2. installs the Python packages from requirements.txt (first run only)
// 3. downloads NHL history and trains the models if there is no database yet
// 4. starts the dashboard at http://localhost:8000
//
// The engine itself is Python (see oddity/). This file only launches it.
const { spawnSync, spawn } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");

const root = __dirname;
const isWin = process.platform === "win32";
const venvPython = path.join(root, ".venv", isWin ? "Scripts/python.exe" : "bin/python");
const port = process.env.PORT || "8000";

function run(cmd, args, label) {
  console.log(`\n> ${label}`);
  const r = spawnSync(cmd, args, { cwd: root, stdio: "inherit" });
  if (r.status !== 0) {
    console.error(`\nFailed: ${label}`);
    process.exit(r.status || 1);
  }
}

function findPython() {
  for (const candidate of ["python3", "python"]) {
    const r = spawnSync(candidate, ["-c", "import sys; print(sys.version_info >= (3, 10))"], { encoding: "utf8" });
    if (r.status === 0 && r.stdout.trim() === "True") return candidate;
  }
  console.error("Oddity needs Python 3.10 or newer. Install it from https://www.python.org and try again.");
  process.exit(1);
}

if (!fs.existsSync(venvPython)) {
  run(findPython(), ["-m", "venv", ".venv"], "Creating Python environment (.venv)");
  run(venvPython, ["-m", "pip", "install", "-q", "-r", "requirements.txt"], "Installing Python packages");
}

if (!fs.existsSync(path.join(root, "data", "oddity.db"))) {
  run(venvPython, ["-m", "oddity", "setup"], "First-time setup: downloading NHL history and training models (about 2 minutes)");
}

console.log(`\nOddity is starting at http://localhost:${port}  (Ctrl+C to stop)`);
const server = spawn(venvPython, ["-m", "oddity", "serve", "--port", port], { cwd: root, stdio: "inherit" });
server.on("exit", (code) => process.exit(code ?? 0));
process.on("SIGINT", () => server.kill("SIGINT"));
