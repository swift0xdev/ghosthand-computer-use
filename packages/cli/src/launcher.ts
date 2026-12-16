import { spawn, spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

export interface RuntimeCandidate {
  command: string;
  prefixArgs: string[];
  label: string;
}

function commandExists(cmd: string): boolean {
  const probe = spawnSync("where.exe", [cmd], { stdio: "ignore" });
  return probe.status === 0;
}

export function resolvePythonBackend(cwd: string = process.cwd()): RuntimeCandidate {
  const localVenvPy = path.join(cwd, ".venv", "Scripts", "python.exe");
  if (fs.existsSync(localVenvPy)) {
    return { command: localVenvPy, prefixArgs: ["-m", "ghosthand"], label: "local .venv" };
  }
  if (commandExists("ghosthand")) {
    return { command: "ghosthand", prefixArgs: [], label: "global ghosthand CLI" };
  }
  if (commandExists("uvx")) {
    return {
      command: "uvx",
      prefixArgs: ["--from", "ghosthand-computer-use", "ghosthand"],
      label: "uvx",
    };
  }
  if (commandExists("uv")) {
    return {
      command: "uv",
      prefixArgs: ["run", "ghosthand"],
      label: "uv run",
    };
  }
  if (commandExists("python")) {
    return { command: "python", prefixArgs: ["-m", "ghosthand"], label: "system python" };
  }
  throw new Error(
    "No GhostHand Python runtime found. Install uv (https://docs.astral.sh/uv/) or Python 3.13+."
  );
}

export function forwardToBackend(args: string[], cwd: string = process.cwd()): Promise<number> {
  if (process.platform !== "win32") {
    return Promise.reject(
      new Error(`ghosthand-computer-use currently targets Windows (detected: ${process.platform}).`)
    );
  }
  const backend = resolvePythonBackend(cwd);
  return new Promise((resolve, reject) => {
    const child = spawn(backend.command, [...backend.prefixArgs, ...args], {
      cwd,
      stdio: "inherit",
      windowsHide: false,
    });
    child.on("error", reject);
    child.on("exit", (code) => resolve(code ?? 1));
  });
}
