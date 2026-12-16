import fs from "node:fs";
import os from "node:os";
import path from "node:path";

export interface HarnessDefinition {
  id: string;
  name: string;
  configPath: string;
  rootKey: string;
  format: "json" | "toml";
  style: "standard" | "opencode" | "zed";
}

export const HARNESS_ALIASES: Record<string, string> = {
  agy: "antigravity",
  "agy-cli": "antigravity",
  "antigravity-ide": "antigravity",
  "antigravity-cli": "antigravity",
  "opencode-cli": "opencode",
  "open-code": "opencode",
  claude: "claude-code",
  "claude-cli": "claude-code",
  claudecode: "claude-code",
  "zcode-cli": "zcode",
  "z-code": "zcode",
  "codex-cli": "codex",
};

export function resolveHarnessId(id: string): string {
  const key = id.trim().toLowerCase();
  return HARNESS_ALIASES[key] ?? key;
}

export function getHarnesses(home: string = os.homedir()): HarnessDefinition[] {
  const appData = process.env.APPDATA || path.join(home, "AppData", "Roaming");
  const xdgConfig = process.env.XDG_CONFIG_HOME || path.join(home, ".config");
  return [
    {
      id: "antigravity",
      name: "Antigravity (IDE / agy CLI)",
      configPath: path.join(home, ".gemini", "config", "mcp_config.json"),
      rootKey: "mcpServers",
      format: "json",
      style: "standard",
    },
    {
      id: "opencode",
      name: "OpenCode (Desktop / opencode-cli)",
      configPath: path.join(xdgConfig, "opencode", "opencode.json"),
      rootKey: "mcp",
      format: "json",
      style: "opencode",
    },
    {
      id: "claude-code",
      name: "Claude Code (IDE / claude CLI)",
      configPath: path.join(home, ".claude.json"),
      rootKey: "mcpServers",
      format: "json",
      style: "standard",
    },
    {
      id: "zcode",
      name: "ZCode",
      configPath: path.join(home, ".zcode", "mcp.json"),
      rootKey: "mcpServers",
      format: "json",
      style: "standard",
    },
    {
      id: "freebuff",
      name: "Freebuff",
      configPath: path.join(home, ".freebuff", "mcp.json"),
      rootKey: "mcpServers",
      format: "json",
      style: "standard",
    },
    {
      id: "claude-desktop",
      name: "Claude Desktop",
      configPath: path.join(appData, "Claude", "claude_desktop_config.json"),
      rootKey: "mcpServers",
      format: "json",
      style: "standard",
    },
    {
      id: "cursor",
      name: "Cursor",
      configPath: path.join(home, ".cursor", "mcp.json"),
      rootKey: "mcpServers",
      format: "json",
      style: "standard",
    },
    {
      id: "windsurf",
      name: "Windsurf",
      configPath: path.join(home, ".codeium", "windsurf", "mcp_config.json"),
      rootKey: "mcpServers",
      format: "json",
      style: "standard",
    },
    {
      id: "cline",
      name: "Cline",
      configPath: path.join(
        appData,
        "Code",
        "User",
        "globalStorage",
        "saoudrizwan.claude-dev",
        "settings",
        "cline_mcp_settings.json"
      ),
      rootKey: "mcpServers",
      format: "json",
      style: "standard",
    },
    {
      id: "codex",
      name: "OpenAI Codex CLI",
      configPath: path.join(home, ".codex", "config.toml"),
      rootKey: "mcp_servers",
      format: "toml",
      style: "standard",
    },
    {
      id: "zed",
      name: "Zed",
      configPath: path.join(appData, "Zed", "settings.json"),
      rootKey: "context_servers",
      format: "json",
      style: "zed",
    },
  ];
}

const SERVER_NAME_RE = /^[A-Za-z0-9_-]+$/;

function escapeTomlString(val: string): string {
  return val
    .replace(/\\/g, "\\\\")
    .replace(/"/g, '\\"')
    .replace(/\n/g, "\\n")
    .replace(/\r/g, "\\r")
    .replace(/\t/g, "\\t");
}

function escapeRegExp(val: string): string {
  return val.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

export function stripJsoncComments(text: string): string {
  return text.replace(/("(?:\\.|[^"\\])*")|\/\/[^\r\n]*|\/\*[\s\S]*?\*\//g, (_m, strGroup) =>
    strGroup ? strGroup : ""
  );
}

export function writeHarnessEntry(
  def: HarnessDefinition,
  command: string,
  args: string[],
  serverName: string = "ghosthand"
): void {
  const safeName = serverName.trim();
  if (!SERVER_NAME_RE.test(safeName)) {
    throw new Error(`Invalid MCP serverName '${serverName}'`);
  }

  fs.mkdirSync(path.dirname(def.configPath), { recursive: true });
  if (fs.existsSync(def.configPath)) {
    fs.copyFileSync(def.configPath, `${def.configPath}.bak`);
  }

  if (def.format === "toml") {
    const existing = fs.existsSync(def.configPath)
      ? fs.readFileSync(def.configPath, "utf8")
      : "";
    const header = `[${def.rootKey}.${safeName}]`;
    const escapedCmd = escapeTomlString(command);
    const argsList = args.map((a) => `"${escapeTomlString(a)}"`).join(", ");
    const block = `${header}\ncommand = "${escapedCmd}"\nargs = [${argsList}]\n`;
    const re = new RegExp(
      `^\\[${escapeRegExp(def.rootKey)}\\.${escapeRegExp(safeName)}\\][\\s\\S]*?(?=^\\[|(?![\\s\\S]))`,
      "m"
    );
    const next = re.test(existing)
      ? existing.replace(re, `${block}\n`)
      : `${existing}${existing && !existing.endsWith("\n") ? "\n" : ""}${existing ? "\n" : ""}${block}`;
    fs.writeFileSync(def.configPath, next, "utf8");
    return;
  }

  let data: Record<string, unknown> = {};
  if (fs.existsSync(def.configPath)) {
    const raw = fs.readFileSync(def.configPath, "utf8").trim();
    if (raw) {
      data = JSON.parse(stripJsoncComments(raw)) as Record<string, unknown>;
    }
  }
  const section =
    (typeof data[def.rootKey] === "object" && data[def.rootKey] !== null
      ? (data[def.rootKey] as Record<string, unknown>)
      : {});

  if (def.style === "opencode") {
    section[safeName] = { type: "local", command: [command, ...args], enabled: true };
  } else if (def.style === "zed") {
    section[safeName] = { source: "custom", command, args };
  } else {
    section[safeName] = { command, args };
  }
  data[def.rootKey] = section;
  fs.writeFileSync(def.configPath, `${JSON.stringify(data, null, 2)}\n`, "utf8");
}
