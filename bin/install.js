#!/usr/bin/env node
"use strict";

const path = require("node:path");
const { spawnSync } = require("node:child_process");

const installer = path.resolve(__dirname, "..", "install.py");
const candidates = process.platform === "win32" ? [["py", "-3"], ["python"]] : [["python3"], ["python"]];
for (const [executable, ...prefix] of candidates) {
  const probe = spawnSync(executable, [...prefix, "-c", "import sys,sqlite3; sys.exit(sys.version_info < (3, 9))"]);
  if (probe.status !== 0) continue;
  const run = spawnSync(executable, [...prefix, installer, ...process.argv.slice(2)], { stdio: "inherit" });
  process.exit(run.status ?? 1);
}
console.error("Remember requires Python 3.9+ with sqlite3.");
process.exit(1);
