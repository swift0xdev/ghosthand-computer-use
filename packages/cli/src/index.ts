#!/usr/bin/env node
import { getHarnesses, resolveHarnessId, writeHarnessEntry } from "./harnesses.js";
import { forwardToBackend } from "./launcher.js";

async function main(): Promise<void> {
  const args = process.argv.slice(2);
  if (args.length === 0) {
    console.log("GhostHand Computer Use CLI (Windows 10/11 MCP)");
    console.log("Usage:");
    console.log("  npx ghosthand-computer-use serve [--profile compact|full]");
    console.log("  npx ghosthand-computer-use init [--target antigravity|agy|opencode|opencode-cli|claude-code|claude|zcode|freebuff|cursor|codex|all|detected]");
    console.log("  npx ghosthand-computer-use install-skills [--target all]");
    console.log("  npx ghosthand-computer-use doctor");
    console.log("  npx ghosthand-computer-use inspect");
    process.exit(0);
  }

  if (args[0] === "init-npx") {
    const targetArgIdx = args.indexOf("--target");
    const rawTarget = targetArgIdx >= 0 ? args[targetArgIdx + 1] : "all";
    const resolved = rawTarget === "all" ? "all" : resolveHarnessId(rawTarget);
    const defs = getHarnesses().filter((h) => resolved === "all" || h.id === resolved);
    for (const def of defs) {
      writeHarnessEntry(def, "npx", ["-y", "ghosthand-computer-use", "serve", "--profile", "full"]);
      console.log(`Configured ${def.name}: ${def.configPath}`);
    }
    process.exit(0);
  }

  const exitCode = await forwardToBackend(args);
  process.exit(exitCode);
}

main().catch((err) => {
  console.error(`[ghosthand] ${err instanceof Error ? err.message : String(err)}`);
  process.exit(1);
});
