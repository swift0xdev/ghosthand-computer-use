# Harness Integration Guide

Run `uv run ghosthand init --target detected` or `uv run ghosthand init --target all` to configure any of the **11 supported MCP clients** automatically (preserving `.bak` backups before writing and installing the 4 bundled Agent Skills):

| Harness | Target ID / Aliases | Config Path | Key |
|---|---|---|---|
| **Antigravity (IDE / `agy` CLI)** | `antigravity`, `agy`, `agy-cli` | `~/.gemini/config/mcp_config.json` | `mcpServers.ghosthand` |
| **OpenCode (Desktop / `opencode-cli`)** | `opencode`, `opencode-cli` | `~/.config/opencode/opencode.json` | `mcp.ghosthand` |
| **Claude Code (IDE / `claude` CLI)** | `claude-code`, `claude`, `claude-cli` | `~/.claude.json` | `mcpServers.ghosthand` |
| **ZCode** | `zcode`, `zcode-cli` | `~/.zcode/mcp.json` | `mcpServers.ghosthand` |
| **Freebuff** | `freebuff` | `~/.freebuff/mcp.json` | `mcpServers.ghosthand` |
| **Claude Desktop** | `claude-desktop` | `%APPDATA%\Claude\claude_desktop_config.json` | `mcpServers.ghosthand` |
| **Cursor** | `cursor` | `~/.cursor/mcp.json` | `mcpServers.ghosthand` |
| **Windsurf** | `windsurf` | `~/.codeium/windsurf/mcp_config.json` | `mcpServers.ghosthand` |
| **Cline (VS Code)** | `cline` | `%APPDATA%\Code\User\globalStorage\saoudrizwan.claude-dev\settings\cline_mcp_settings.json` | `mcpServers.ghosthand` |
| **OpenAI Codex CLI** | `codex`, `codex-cli` | `~/.codex/config.toml` | `[mcp_servers.ghosthand]` |
| **Zed** | `zed` | `%APPDATA%\Zed\settings.json` | `context_servers.ghosthand` |

For step-by-step manual copy-paste snippets and troubleshooting on Windows 10 & Windows 11, see [HOW_TO_USE.md](HOW_TO_USE.md).
