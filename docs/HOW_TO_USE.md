# How to Use GhostHand (`ghosthand-computer-use`)

Complete guide for setting up, configuring, and mastering **GhostHand** on **Windows 10** and **Windows 11** — whether you let your AI agent set it up automatically or install it manually yourself.

---

## Table of Contents

1. [System Requirements (Windows 10 & Windows 11)](#1-system-requirements-windows-10--windows-11)
2. [Fastest Setup — Let Your AI Agent Do It (`AGENTS.md`)](#2-fastest-setup--let-your-ai-agent-do-it-agentsmd)
3. [1-Command Setup (Recommended for Humans)](#3-1-command-setup-recommended-for-humans)
4. [Manual Configuration (Copy-Paste Snippets for Every Harness)](#4-manual-configuration-copy-paste-snippets-for-every-harness)
   - [Antigravity IDE & `agy` CLI](#antigravity-ide--agy-cli)
   - [OpenCode Desktop & `opencode-cli`](#opencode-desktop--opencode-cli)
   - [Claude Code & `claude` CLI](#claude-code--claude-cli)
   - [ZCode](#zcode)
   - [Freebuff](#freebuff)
   - [Cursor](#cursor)
   - [OpenAI Codex CLI](#openai-codex-cli)
   - [Windsurf](#windsurf)
   - [Claude Desktop](#claude-desktop)
   - [Cline (VS Code)](#cline-vs-code)
   - [Zed](#zed)
5. [Installing the 4 Bundled Agent Skills](#5-installing-the-4-bundled-agent-skills)
6. [Live VisualFX HUD, Input Shield & Instant STOP Controls](#6-live-visualfx-hud-input-shield--instant-stop-controls)
7. [Enabling Ultra-Fast Browser CDP Mode (Optional)](#7-enabling-ultra-fast-browser-cdp-mode-optional)
8. [Full CLI Reference](#8-full-cli-reference)
9. [Safety Presets & Policy Configuration](#9-safety-presets--policy-configuration)
10. [Troubleshooting (Windows 10 & Windows 11)](#10-troubleshooting-windows-10--windows-11)

---

## 1. System Requirements (Windows 10 & Windows 11)

| Requirement | Supported Versions | Notes |
|---|---|---|
| **Operating System** | **Windows 10** (all builds 1507–22H2, 64-bit) & **Windows 11** (21H2–24H2+, 64-bit) | Native Win32/COM/DWM/UIA; automatic Per-Monitor V2 -> PerMonitor -> SystemAware DPI fallback |
| **Python / `uv`** | Python `3.13+` (auto-installed by [`uv`](https://docs.astral.sh/uv/)) | `uv` handles isolated `.venv` creation cleanly |
| **Node.js (Optional)** | Node `20+` | Only needed if you use the `packages/cli` (`npx`) wrapper |
| **Offline OCR (Optional)** | Built-in `Windows.Media.Ocr` (`--extra ocr`) | Works 100% offline on both Windows 10 and Windows 11 |

> **Windows 10 Display Affinity Note:** On Windows 10 build 2004+ and all Windows 11 builds, GhostHand applies `WDA_EXCLUDEFROMCAPTURE` so the Arctic Frost glow and Dynamic Island HUD are 100% invisible to screen captures and OCR. On older pre-2004 Windows 10 builds, GhostHand degrades gracefully without error.

---

## 2. Fastest Setup — Let Your AI Agent Do It (`AGENTS.md`)

Simply paste this prompt into **Antigravity (`agy`)**, **OpenCode (`opencode-cli`)**, **Claude Code (`claude`)**, **ZCode**, **Freebuff**, **Cursor**, or **Codex**:

```text
Clone and set up https://github.com/swift0xdev/ghosthand-computer-use on this Windows machine by following its AGENTS.md instructions for my current harness, run doctor + eval to verify, and tell me when to restart.
```

Your agent will read [`AGENTS.md`](../AGENTS.md), install dependencies, wire your exact MCP config file (backing up the original to `*.bak`), install all 4 bundled Agent Skills, and run diagnostics automatically.

---

## 3. 1-Command Setup (Recommended for Humans)

Open **PowerShell** on Windows 10 or Windows 11:

```powershell
# 1. Install uv (skip if you already have uv)
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"

# 2. Clone GhostHand
git clone https://github.com/swift0xdev/ghosthand-computer-use.git "$env:USERPROFILE\ghosthand-computer-use"
cd "$env:USERPROFILE\ghosthand-computer-use"

# 3. Install Python 3.13 + dependencies + offline Windows OCR
uv sync --extra ocr

# 4. Run diagnostics to confirm everything works on your PC
uv run ghosthand doctor

# 5. Auto-configure your AI harnesses + install the 4 bundled Agent Skills
uv run ghosthand init --target detected
```

Want to target specific harnesses explicitly? Use any harness ID or shorthand alias:

```powershell
# Antigravity (agy), OpenCode (opencode-cli), Claude Code (claude), and ZCode all at once:
uv run ghosthand init -T agy -T opencode-cli -T claude -T zcode

# Or see all 11 supported harnesses and whether each config exists on your PC:
uv run ghosthand init --list
```

**Restart / reload your AI client** after `ghosthand init` completes — you will immediately see the `ghosthand` MCP server and its **44 tools** (or **11 tools** with `--profile compact`).

---

## 4. Manual Configuration (Copy-Paste Snippets for Every Harness)

If you prefer wiring the MCP config file manually, replace `C:\\Users\\YOUR_NAME\\ghosthand-computer-use\\.venv\\Scripts\\python.exe` with the path returned by:

```powershell
(Resolve-Path "$env:USERPROFILE\ghosthand-computer-use\.venv\Scripts\python.exe").Path
```

> **Tip:** You can switch `--profile full` (44 tools) to `--profile compact` (11 essential tools) for faster prompt caching on smaller models.

### Antigravity IDE & `agy` CLI
**File:** `%USERPROFILE%\.gemini\config\mcp_config.json`
```json
{
  "mcpServers": {
    "ghosthand": {
      "command": "C:\\Users\\YOUR_NAME\\ghosthand-computer-use\\.venv\\Scripts\\python.exe",
      "args": ["-m", "ghosthand", "serve", "--profile", "full"]
    }
  }
}
```

### OpenCode Desktop & `opencode-cli`
**File:** `%USERPROFILE%\.config\opencode\opencode.json`
```json
{
  "mcp": {
    "ghosthand": {
      "type": "local",
      "command": [
        "C:\\Users\\YOUR_NAME\\ghosthand-computer-use\\.venv\\Scripts\\python.exe",
        "-m",
        "ghosthand",
        "serve",
        "--profile",
        "full"
      ],
      "enabled": true
    }
  }
}
```

### Claude Code & `claude` CLI
**Option A — Official CLI command:**
```powershell
claude mcp add --transport stdio --scope user ghosthand -- "C:\Users\YOUR_NAME\ghosthand-computer-use\.venv\Scripts\python.exe" -m ghosthand serve --profile full
```
**Option B — Manual file (`%USERPROFILE%\.claude.json`):**
```json
{
  "mcpServers": {
    "ghosthand": {
      "command": "C:\\Users\\YOUR_NAME\\ghosthand-computer-use\\.venv\\Scripts\\python.exe",
      "args": ["-m", "ghosthand", "serve", "--profile", "full"]
    }
  }
}
```

### ZCode
**File:** `%USERPROFILE%\.zcode\mcp.json`
```json
{
  "mcpServers": {
    "ghosthand": {
      "command": "C:\\Users\\YOUR_NAME\\ghosthand-computer-use\\.venv\\Scripts\\python.exe",
      "args": ["-m", "ghosthand", "serve", "--profile", "full"]
    }
  }
}
```

### Freebuff
**File:** `%USERPROFILE%\.freebuff\mcp.json`
```json
{
  "mcpServers": {
    "ghosthand": {
      "command": "C:\\Users\\YOUR_NAME\\ghosthand-computer-use\\.venv\\Scripts\\python.exe",
      "args": ["-m", "ghosthand", "serve", "--profile", "full"]
    }
  }
}
```

### Cursor
**File:** `%USERPROFILE%\.cursor\mcp.json`
```json
{
  "mcpServers": {
    "ghosthand": {
      "command": "C:\\Users\\YOUR_NAME\\ghosthand-computer-use\\.venv\\Scripts\\python.exe",
      "args": ["-m", "ghosthand", "serve", "--profile", "full"]
    }
  }
}
```

### OpenAI Codex CLI
**File:** `%USERPROFILE%\.codex\config.toml`
```toml
[mcp_servers.ghosthand]
command = "C:\\Users\\YOUR_NAME\\ghosthand-computer-use\\.venv\\Scripts\\python.exe"
args = ["-m", "ghosthand", "serve", "--profile", "full"]
```

### Windsurf
**File:** `%USERPROFILE%\.codeium\windsurf\mcp_config.json`
```json
{
  "mcpServers": {
    "ghosthand": {
      "command": "C:\\Users\\YOUR_NAME\\ghosthand-computer-use\\.venv\\Scripts\\python.exe",
      "args": ["-m", "ghosthand", "serve", "--profile", "full"]
    }
  }
}
```

### Claude Desktop
**File:** `%APPDATA%\Claude\claude_desktop_config.json`
```json
{
  "mcpServers": {
    "ghosthand": {
      "command": "C:\\Users\\YOUR_NAME\\ghosthand-computer-use\\.venv\\Scripts\\python.exe",
      "args": ["-m", "ghosthand", "serve", "--profile", "full"]
    }
  }
}
```

### Cline (VS Code)
**File:** `%APPDATA%\Code\User\globalStorage\saoudrizwan.claude-dev\settings\cline_mcp_settings.json`
```json
{
  "mcpServers": {
    "ghosthand": {
      "command": "C:\\Users\\YOUR_NAME\\ghosthand-computer-use\\.venv\\Scripts\\python.exe",
      "args": ["-m", "ghosthand", "serve", "--profile", "full"]
    }
  }
}
```

### Zed
**File:** `%APPDATA%\Zed\settings.json`
```json
{
  "context_servers": {
    "ghosthand": {
      "source": "custom",
      "command": "C:\\Users\\YOUR_NAME\\ghosthand-computer-use\\.venv\\Scripts\\python.exe",
      "args": ["-m", "ghosthand", "serve", "--profile", "full"]
    }
  }
}
```

---

## 5. Installing the 4 Bundled Agent Skills

GhostHand ships with **4 specialized Agent Skills** that dramatically improve agent speed, accuracy, and error recovery:

- `ghosthand` — Core operator workflow, `state_id` loop, HUD controls
- `ghosthand-browser-mastery` — Zero omnibox autocomplete hijacks, clean tab management, CDP acceleration, download verification
- `ghosthand-speed-and-precision` — Token-minimal `include_screenshot=False`, `act_batch` chaining, DPI-safe targeting
- `ghosthand-error-recovery-and-safety` — Escalation ladders, `#32770` Save/Open dialog shortcuts, prompt-injection defense

Install them into all your harnesses in one command:

```powershell
# Install into every supported skill directory (Antigravity, OpenCode, Claude Code, ZCode, Cursor, Codex, ~/.agents)
uv run ghosthand install-skills --target all

# Or inspect all available skill targets
uv run ghosthand install-skills --list
```

Even without local installation, every MCP client can also read the skills directly over MCP resources (`ghosthand://skills`) and MCP prompts (`browser_mastery_playbook`, `speed_and_precision_playbook`, `error_recovery_and_safety_playbook`).

---

## 6. Live VisualFX HUD, Input Shield & Instant STOP Controls

Whenever your AI agent executes desktop actions, GhostHand automatically activates its **60 FPS Arctic Frost VisualFX Engine** (and stays completely dormant while idle):

- **Arctic Frost Perimeter Glow:** Soft crystalline edge glow around your active monitor.
- **Obsidian-Cyan Agent Cursor:** 4× supersampled dark cursor with electric-cyan rim, comet trail, click shockwaves, Target Lock-On corner brackets, and Keycap Toasts (`CTRL + T`, `ENTER`).
- **Single-Cursor Clarity & HumanInputShield:** While the agent is actively driving the desktop, GhostHand hides the duplicate OS cursor and shields the screen from accidental human bumps so your hand and the AI never fight over focus.
- **3 Instant Ways to Take Back Control Anytime:**
  1. Click the **`■ Stop`** button on the top-center **Dynamic Island HUD**.
  2. Double-tap **`Esc`** rapidly (`Esc × 2`).
  3. Press the global hardware kill-switch **`Ctrl + Alt + Shift + K`**.

Preview the overlay anytime directly from PowerShell:
```powershell
uv run ghosthand overlay --seconds 15 --theme arctic_frost
# Available themes: arctic_frost | neon_cyan | obsidian_pulse
```

---

## 7. Enabling Ultra-Fast Browser CDP Mode (Optional)

GhostHand works out-of-the-box on Chrome, Brave, Edge, Firefox, and Electron apps via native COM UIA + SendInput. If you want **direct DOM, Shadow-DOM piercing, network/console diagnostics, and instant tab switching**, launch your Chromium browser with remote debugging enabled on localhost:

```powershell
# Brave
& "C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe" --remote-debugging-port=9222

# Google Chrome
& "C:\Program Files\Google\Chrome\Application\chrome.exe" --remote-debugging-port=9222

# Microsoft Edge
& "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe" --remote-debugging-port=9222
```

GhostHand automatically detects `127.0.0.1:9222` (`cdp_available: true` in `observe_desktop`).

---

## 8. Full CLI Reference

```powershell
ghosthand serve --transport stdio --profile full          # Run MCP server (stdio)
ghosthand serve --transport streamable-http --port 8765   # Run MCP server (HTTP /mcp)
ghosthand init --target detected                          # Auto-wire detected harnesses + skills
ghosthand init --target all --dry-run                     # Preview all 11 harness changes safely
ghosthand install-skills --target all                     # Install 4 Agent Skills everywhere
ghosthand doctor                                          # Live Windows subsystem diagnostics
ghosthand inspect --ocr --cdp                             # One-shot UIA/OCR/CDP snapshot
ghosthand eval --markdown                                 # Run deterministic 20-case eval suite
ghosthand benchmark --iterations 5 --markdown             # Measure live Windows latencies
ghosthand overlay --seconds 15 --theme arctic_frost       # Preview 60 FPS VisualFX & Dynamic Island
ghosthand dashboard --port 8770                           # Open GhostHand Studio web dashboard
ghosthand replay path\to\session.jsonl                    # Export standalone HTML session replay
ghosthand verify-session path\to\session.jsonl            # Verify cryptographic SHA-256 audit chain
ghosthand presets                                         # List built-in security policy presets
ghosthand export-config                                   # Export default ~/.ghosthand/config.json
```

---

## 9. Safety Presets & Policy Configuration

Lock GhostHand down to specific apps or read-only inspection via CLI flags or `~/.ghosthand/config.json`:

```powershell
# Read-only desktop observation (zero input injected)
ghosthand serve --policy-preset observer-only

# Restrict automation strictly to web browsers
ghosthand serve --policy-preset browser-only

# Restrict automation strictly to code editors & terminals
ghosthand serve --policy-preset ide-only

# Allow only specific process(es)
ghosthand serve --allow-process chrome.exe --allow-process code.exe
```

Customize VisualFX theme, input shield, cursor speed, or custom blocklists via `ghosthand export-config` -> edit `%USERPROFILE%\.ghosthand\config.json` (or set `GHOSTHAND_*` environment variables).

---

## 10. Troubleshooting (Windows 10 & Windows 11)

- **`SendInput` returns Access Denied (Win32 Error 5):** The target window is running elevated as Administrator (e.g., Task Manager, elevated PowerShell, Device Manager). Windows UIPI prevents non-elevated processes from sending input to elevated windows. Either handle the elevated window manually or launch your MCP host elevated if intentional.
- **No `ghosthand` tools appear after `ghosthand init`:** Fully close and reopen your AI IDE / CLI session so it reloads its MCP configuration file.
- **WinRT OCR shows `WARN` in `ghosthand doctor`:** Run `uv sync --extra ocr` inside the repo folder, and ensure at least one Windows language pack (e.g., `en-US`) is installed in Windows Settings -> Time & Language.
- **Tiling Window Managers (GlazeWM, Komorebi, FancyZones):** GhostHand automatically restores minimized windows before maximizing and retries cleanly if a tiling WM re-tiles a frame.
- **Emergency Cursor Recovery:** GhostHand installs `atexit` and thread-shutdown cleanup to always restore your Windows cursors (`SPI_SETCURSORS`). If a process is ever hard-killed with `taskkill /F`, clicking `■ Stop`, running `uv run ghosthand doctor`, or switching mouse scheme in Windows Settings immediately restores system cursors.
