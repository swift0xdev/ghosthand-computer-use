<div align="center">

# GhostHand (`ghosthand-computer-use`)

### **Native Windows 10 & 11 Computer-Use MCP Server for Every AI Agent**

*Give **Antigravity (`agy`)**, **OpenCode (`opencode-cli`)**, **Claude Code (`claude`)**, **ZCode**, **Freebuff**, **Cursor**, **Codex CLI**, **Windsurf**, **Cline**, **Claude Desktop**, and **Zed** real eyes, hands, and a 60 FPS Arctic Frost HUD on Windows.*

[![Windows 10 & 11](https://img.shields.io/badge/Windows-10%20%7C%2011-0078D6?style=for-the-badge&logo=windows&logoColor=white)](docs/HOW_TO_USE.md#1-system-requirements-windows-10--windows-11)
[![MCP Protocol](https://img.shields.io/badge/MCP-stdio%20%2B%20HTTP-0EA5E9?style=for-the-badge)](docs/tools-reference.md)
[![Python 3.13+](https://img.shields.io/badge/Python-3.13%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](pyproject.toml)
[![44 Tools + 4 Skills](https://img.shields.io/badge/Tools-44%20%2B%204%20Skills-10B981?style=for-the-badge)](skills/)
[![Eval Score 20/20](https://img.shields.io/badge/Eval-20%2F20%20(100%25)-22C55E?style=for-the-badge)](#measured-windows-benchmarks)
[![MIT License](https://img.shields.io/badge/License-MIT-F59E0B?style=for-the-badge)](LICENSE)

<br />

<img src="docs/assets/ghosthand-hud-preview.png" alt="GhostHand 60 FPS Arctic Frost VisualFX — 4x SSAA Dynamic Island STOP HUD, Obsidian-Cyan Agent Cursor & Keycap Toast" width="760" />

<br />

**[AI Agent Auto-Setup (`AGENTS.md`)](AGENTS.md)** &nbsp;·&nbsp; **[How to Use Guide](docs/HOW_TO_USE.md)** &nbsp;·&nbsp; **[44 MCP Tools](docs/tools-reference.md)** &nbsp;·&nbsp; **[Security & Safety](SECURITY.md)** &nbsp;·&nbsp; **[Engineering Audit](AUDIT.md)**

</div>

---

## Paste One Link to Your AI Agent — Done in 60 Seconds

Most developers don't configure MCP servers by hand anymore. GhostHand ships with a dedicated **[`AGENTS.md`](AGENTS.md)** auto-setup playbook — just paste this repo link into **Antigravity (`agy`)**, **OpenCode (`opencode-cli`)**, **Claude Code (`claude`)**, **ZCode**, **Freebuff**, **Cursor**, or **Codex**:

```text
Clone and set up https://github.com/swift0xdev/ghosthand-computer-use on this Windows machine by following its AGENTS.md instructions for my current harness, run doctor + eval to verify, and tell me when to restart.
```

Prefer doing it yourself? Jump to **[Quick Start (1 Command)](#quick-start-windows-10--11)** or the full manual guide in **[`docs/HOW_TO_USE.md`](docs/HOW_TO_USE.md)**.

---

## What Makes GhostHand Different?

No `pyautogui` hacks. No sluggish PowerShell UIA loops. No macOS-only assumptions bolted onto Windows. **GhostHand is engineered natively for Windows 10 & Windows 11 from the Win32/COM layer up:**

- **3 ms Native COM UI Automation (`IUIAutomation` + `CacheRequest` on STA):** Single-call batched property retrieval with smart noise pruning, ARIA tab preservation, `#32770` Save/Open dialog compaction, and live browser tab metadata.
- **60 FPS Arctic Frost VisualFX & Dynamic Island HUD:** Per-pixel alpha layered Win32 overlay (`UpdateLayeredWindow` + `WDA_EXCLUDEFROMCAPTURE` invisible to screenshots/OCR) with a 4× SSAA **Dynamic Island** status bar + clickable **`■ Stop`** button, Obsidian-Cyan agent cursor, comet trail, click shockwaves, Target Lock-On brackets, and Keycap Toasts (`CTRL + T`).
- **HumanInputShield & Single-Cursor Clarity:** While the AI is actively executing, GhostHand hides the duplicate Windows cursor and blocks accidental human mouse/keyboard interference — while keeping **`■ Stop`**, **`Esc × 2`**, and **`Ctrl+Alt+Shift+K`** instantaneously active at all times.
- **90 Hz Bezier Motion & Spatial Cursor Choreography:** Fluid eased cursor gliding, 110 Hz inertial smooth scrolling, and automatic visual cursor targeting even for keyboard shortcuts (`Enter`, `Ctrl+T`, `Alt+N`).
- **Multi-Modal Grounding Fusion:** COM UIA + offline `Windows.Media.Ocr` + Set-of-Mark (SoM) badges + `0..1000` Per-Monitor V2 DPI normalized coordinates + Chrome/Edge/Brave/Electron **CDP** Shadow-DOM piercing + OpenCV-free visual template matching + 3× sub-grid zoom.
- **4 Bundled Production Agent Skills:** Ships with battle-tested `SKILL.md` playbooks (installed automatically via `ghosthand init` and exposed over MCP Resources & Prompts) covering Browser Mastery, Speed & Precision, and Error Recovery & Prompt-Injection Defense.
- **Enterprise-Grade Safety & Tamper-Evident Audit:** Sensitive-app blocklist (`1Password`, `Bitwarden`, `KeePass`, UAC, Lock Screen), automatic visual password masking (`[REDACTED]`), secret-scrubbed SHA-256 chained `.jsonl` audit logs, standalone HTML session replay, and 5 security policy presets.

---

## Comparison with Existing Open-Source Computer-Use Projects

| Capability | **GhostHand** | `iFurySt/open-computer-use` | `injaneity/pi-computer-use` | `CursorTouch/Windows-MCP` | `showlab/computer_use_ootb` |
|---|:---:|:---:|:---:|:---:|:---:|
| **Universal MCP (`stdio` + `Streamable HTTP`)** | **Yes (44 tools)** | Yes | Pi-only extension | Yes | No |
| **Native Windows 10 & 11 COM UIA (`CacheRequest` STA)** | **Yes (3.1 ms)** | PowerShell wrapper | Native helper | Uncached Python | No |
| **60 FPS Dynamic Island STOP HUD + Arctic Frost VisualFX** | **Yes (4× SSAA)** | No | No | No | No |
| **HumanInputShield + Single-Cursor Lock + `Esc×2` Stop** | **Yes** | macOS only | No | No | No |
| **Immutable `state_id` + Structural Diffing + `act_batch`** | **Yes** | No | Yes | No | No |
| **Set-of-Mark (SoM) + Per-Monitor V2 DPI (`0..1000`)** | **Yes** | Partial | Partial | Partial | Single screen |
| **Offline `Windows.Media.Ocr` Word/Line Fusion** | **Yes (13.3 ms)** | No | No | No | No |
| **Chrome / Brave / Edge / Electron CDP + Shadow DOM** | **Yes** | No | Yes | DOM mode | No |
| **Layout-Independent `KEYEVENTF_UNICODE` + Scancodes** | **Yes** | Partial | Yes | Partial | `pyautogui` |
| **Sensitive-App Blocklist + Visual Password Redaction** | **Yes** | Partial | Yes | No | No |
| **Cryptographic JSONL Audit Chain + HTML Replay** | **Yes** | No | No | No | No |
| **Bundled Agent Skills (`SKILL.md` + MCP Resources)** | **4 Skills** | 1 Skill | No | No | No |
| **1-Command Auto-Installer (`ghosthand init`)** | **11 Harnesses** | Skill only | Pi only | Manual | No |

---

## Supported AI Harnesses (11 Clients + Aliases)

Works out-of-the-box on **Windows 10** and **Windows 11** across every major coding agent and MCP client:

| Harness | CLI Target / Alias | Auto-Configured File | Bundled Skills Path |
|---|---|---|---|
| **Antigravity (IDE & `agy` CLI)** | `antigravity` / `agy` | `~/.gemini/config/mcp_config.json` | `~/.gemini/config/skills/` |
| **OpenCode (Desktop & `opencode-cli`)** | `opencode` / `opencode-cli` | `~/.config/opencode/opencode.json` | `~/.config/opencode/skills/` |
| **Claude Code (IDE & `claude` CLI)** | `claude-code` / `claude` / `claude-cli` | `~/.claude.json` | `~/.claude/skills/` |
| **ZCode** | `zcode` | `~/.zcode/mcp.json` | `~/.zcode/skills/` |
| **Freebuff** | `freebuff` | `~/.freebuff/mcp.json` | `~/.agents/skills/` |
| **Cursor** | `cursor` | `~/.cursor/mcp.json` | `~/.cursor/skills/` |
| **OpenAI Codex CLI** | `codex` / `codex-cli` | `~/.codex/config.toml` | `~/.codex/skills/` |
| **Windsurf** | `windsurf` | `~/.codeium/windsurf/mcp_config.json` | `~/.agents/skills/` |
| **Claude Desktop** | `claude-desktop` | `%APPDATA%\Claude\claude_desktop_config.json` | `~/.agents/skills/` |
| **Cline (VS Code)** | `cline` | `%APPDATA%\Code\User\...\cline_mcp_settings.json` | `~/.agents/skills/` |
| **Zed** | `zed` | `%APPDATA%\Zed\settings.json` | `~/.agents/skills/` |

---

## Quick Start (Windows 10 & 11)

### 1. Install `uv`, Clone & Sync
```powershell
# Install uv if you don't have it yet
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"

# Clone & install Python 3.13 + dependencies + offline Windows OCR
git clone https://github.com/swift0xdev/ghosthand-computer-use.git "$env:USERPROFILE\ghosthand-computer-use"
cd "$env:USERPROFILE\ghosthand-computer-use"
uv sync --extra ocr
```

### 2. Run Live Host Diagnostics & Eval Scorecard
```powershell
uv run ghosthand doctor
uv run ghosthand eval --markdown
```

### 3. Auto-Configure Your Harnesses + 4 Bundled Agent Skills
```powershell
# Auto-detect every installed harness on your PC (backs up existing configs to *.bak):
uv run ghosthand init --target detected

# Or wire Antigravity (agy), OpenCode, Claude Code, and ZCode explicitly:
uv run ghosthand init -T agy -T opencode -T claude-code -T zcode

# Preview all 11 supported harness paths without modifying anything:
uv run ghosthand init --list
```

Restart your IDE or CLI session — GhostHand is ready! For manual JSON/TOML configs, themes, CDP setup, and troubleshooting, see **[`docs/HOW_TO_USE.md`](docs/HOW_TO_USE.md)**.

---

## Architecture

```text
MCP Client (Antigravity / agy / OpenCode / Claude Code / ZCode / Freebuff / Cursor / Codex)
        │  stdio (clean stdout JSON-RPC)  or  Streamable HTTP (/mcp)
        ▼
┌───────────────────────────────────────────────────────────────────────────┐
│                GhostHand MCP Server v0.9.0 (44 Tools + 4 Skills)          │
│     Profiles: `compact` (11 core tools)  │  `full` (44 tools + HUD)       │
├─────────────────────┬───────────────────────┬─────────────────────────────┤
│ Grounding Engine    │ Actuation & VisualFX  │ Safety, State & Audit       │
│ • COM IUIAutomation │ • Direct UIA Patterns │ • Monotonic state_id Store  │
│   (STA + CacheReq)  │ • 90Hz Bezier Mouse & │ • Structural UIA State Diff │
│ • mss / WGC / GDI   │   110Hz Smooth Scroll │ • HumanInputShield + Cursor │
│ • SoM Overlay       │ • Spatial Choreography│   Hider + Dynamic Island UI │
│ • WinRT OCR Fusion  │ • KEYEVENTF_UNICODE   │ • Sensitive-App Blocklist   │
│ • Chrome/Brave CDP  │ • PostMessageW BgMode │ • Visual Password Redaction │
│ • Template & 3xZoom │ • 60 FPS Arctic Frost │ • ■ Stop / Esc×2 / KillKey  │
│ • Virtual Desktops  │   (4× SSAA + NoCapt)  │ • SHA-256 JSONL + HTML Play │
└─────────────────────┴───────────────────────┴─────────────────────────────┘
```

---

## 4 Bundled Agent Skills

GhostHand installs 4 modular skills (`skills/`) into your agent's skill directory and exposes them natively as MCP Resources (`ghosthand://skills`) and Prompts:

| Skill | Purpose |
|---|---|
| [`ghosthand`](skills/ghosthand/SKILL.md) | Core `state_id` observe-act loop, tool selection hierarchy, and Arctic Frost HUD lifecycle |
| [`ghosthand-browser-mastery`](skills/ghosthand-browser-mastery/SKILL.md) | Zero omnibox autocomplete hijacks (`app_action("browser", "navigate")`), tab inspection, download validation, and CDP workflows |
| [`ghosthand-speed-and-precision`](skills/ghosthand-speed-and-precision/SKILL.md) | 2×–6× faster execution via `include_screenshot=False`, `content_only=True`, `act_batch` chaining, and clean workspace minimization |
| [`ghosthand-error-recovery-and-safety`](skills/ghosthand-error-recovery-and-safety/SKILL.md) | Escalation ladder (`UIA` -> `SendInput` -> `zoom_region` -> `OCR`), `#32770` Save/Open dialog shortcuts, UIPI handling, and prompt-injection defense |

---

## Tool Profiles (`--profile compact` vs `--profile full`)

### `compact` Profile (11 Core Tools — Best for Small Context Windows)
`observe_desktop` · `list_windows` · `focus_window` · `launch_app` · `click` · `click_text` · `act_batch` · `type_text` · `press_keys` · `scroll` · `wait_for_idle`

### `full` Profile (All 44 Tools)
Adds:
- **Deep Inspection & Hover:** `inspect_element`, `hover`, `read_element_text`, `search_ui_elements`, `diff_last_states`
- **Precision Vision & OCR:** `zoom_region`, `find_visual_template`, `read_ocr`
- **Non-Intrusive Background Input:** `background_click`, `background_type`, `background_key`
- **Full CDP Browser Engine:** `cdp_list_targets`, `cdp_action`, `cdp_tabs`, `cdp_diagnostics`, `cdp_wait_selector`
- **Native App Packs & Workflows:** `app_action` (`browser` incl. `navigate`/`list_tabs`/`get_downloads`, `vscode`, `terminal`, `explorer`, `settings`), `wait_for_element`, `run_workflow`
- **Window Management & System:** `snap_window`, `manage_window`, `drag`, `execute_uia_action`, `list_monitors`, `list_virtual_desktops`, `clipboard_get`, `clipboard_set`
- **Safety, Policy & VisualFX HUD:** `set_policy_scope`, `get_policy_status`, `reset_killswitch`, `toggle_debug_hud`, `get_recent_events`, `get_session_stats`

---

## Measured Windows Benchmarks

Measured live on Windows via `uv run ghosthand benchmark --iterations 3 --markdown`:

| Operation | Median | Min | Notes |
|---|---:|---:|---|
| `win32.enumerate_monitors` | **0.05 ms** | 0.03 ms | Multi-monitor DPI & work area |
| `win32.enumerate_windows` | **0.05 ms** | 0.04 ms | DWM Z-ordered window scan |
| `uia.walk_and_prune` | **3.08 ms** | 2.87 ms | STA COM `IUIAutomation` + `CacheRequest` |
| `capture.som_render_50` | **8.74 ms** | 8.37 ms | 50 Set-of-Mark interactive badges |
| `ocr.winrt_warm` | **13.29 ms** | 13.17 ms | Offline `Windows.Media.Ocr` |
| `capture.diff_frames_1080p` | **29.33 ms** | 29.06 ms | Block-grid + dHash visual diff |
| `capture.encode_webp_1600` | **93.66 ms** | 79.81 ms | 1080p -> 1600px WebP encode |

Deterministic eval suite (`uv run ghosthand eval --markdown`): **`20/20 (100.0%)`**.

---

## Safety & Emergency Controls

- **Instant Stop Anytime:** Click **`■ Stop`** on the Dynamic Island HUD, double-tap **`Esc`**, or press **`Ctrl+Alt+Shift+K`**.
- **Sensitive-App Blocklist:** Automatically blocks automation against `1Password`, `Bitwarden`, `KeePass`, `KeePassXC`, `LastPass`, `Dashlane`, UAC (`consent.exe`), `CredentialUIBroker`, and Windows Lock Screen.
- **Visual Password Redaction & Secret Scrubbing:** Masks password fields in screenshots and redacts API tokens before logging.
- **5 Built-In Policy Presets:** `observer-only`, `browser-only`, `ide-only`, `office-safe`, `unrestricted-local` (`uv run ghosthand presets`).
- **Tamper-Evident Audit + Replay:** Inspect any session visually via `uv run ghosthand replay session.jsonl` and verify its SHA-256 hash chain via `uv run ghosthand verify-session session.jsonl`.

---

## Development & Contributing

```powershell
uv sync --extra dev --extra ocr
uv run ruff check src tests
uv run mypy src
uv run pytest -v
uv run ghosthand eval --markdown

# Optional TypeScript npx CLI wrapper
cd packages\cli
npm install
npm run check
npm run build
```

See [`CONTRIBUTING.md`](CONTRIBUTING.md), [`SECURITY.md`](SECURITY.md), and [`AUDIT.md`](AUDIT.md) for engineering guidelines and our full security audit report.

## License

Released under the **[MIT License](LICENSE)** — Copyright (c) 2026 GhostHand Contributors.
