<div align="center">

<img src="docs/assets/ghosthand-banner.jpg" alt="GhostHand — Native Windows Computer-Use MCP" width="100%" />

<br /><br />

<img src="docs/assets/ghosthand-logo.jpg" alt="GhostHand Logo" width="112" />

# GHOSTHAND

**The only Windows Computer-Use MCP worth running.**

Native Win32 & COM `IUIAutomation` at **3 ms**. **60 FPS** Arctic Frost overlay & Dynamic Island `STOP` HUD. Hardware `HumanInputShield`. Offline WinRT OCR. Chrome/Brave/Edge CDP. **44 tools + 4 bundled Agent Skills** wired into **11 AI harnesses** in one command.

<br />

[![Windows 10 & 11](https://img.shields.io/badge/Windows-10%20%7C%2011-050811?style=flat-square&logo=windows&logoColor=2AC6FF)](docs/HOW_TO_USE.md#1-system-requirements-windows-10--windows-11)
[![MCP](https://img.shields.io/badge/MCP-stdio%20%2B%20HTTP-050811?style=flat-square&labelColor=050811&color=0C76E0)](docs/tools-reference.md)
[![Python 3.13+](https://img.shields.io/badge/Python-3.13%2B-050811?style=flat-square&logo=python&logoColor=white)](pyproject.toml)
[![Eval 20/20](https://img.shields.io/badge/Eval-20%2F20%20PASS-050811?style=flat-square&color=10B981)](#benchmarks)
[![License](https://img.shields.io/badge/License-Source--Available-050811?style=flat-square&color=EF4444)](LICENSE)

[Agent Auto-Setup (`AGENTS.md`)](AGENTS.md) &nbsp;·&nbsp; [Manual & CLI Guide](docs/HOW_TO_USE.md) &nbsp;·&nbsp; [44 MCP Tools](docs/tools-reference.md) &nbsp;·&nbsp; [Security](SECURITY.md) &nbsp;·&nbsp; [Audit](AUDIT.md)

</div>

---

## Everybody Else Ships Toys. We Shipped the Engine.

Every other "Windows computer-use" repo is a fragile `pyautogui` wrapper, a sluggish PowerShell UIA loop, or a macOS tool with an untested Windows stub bolted on at the end.

**GhostHand is written straight against Windows.**
Direct 64-bit Win32/DWM/COM `IUIAutomation` (`CacheRequest` on a dedicated STA thread), `UpdateLayeredWindow` at 60 FPS, `WDA_EXCLUDEFROMCAPTURE` so the agent never sees its own HUD, low-level `WH_MOUSE_LL` / `WH_KEYBOARD_LL` human input shielding, and zero Electron bloat.

---

## Let Your Agent Install It (Zero Effort)

Drop this link into **Antigravity (`agy`)**, **OpenCode (`opencode-cli`)**, **Claude Code (`claude`)**, **ZCode**, **Freebuff**, **Cursor**, or **Codex**:

```text
Clone and set up https://github.com/swift0xdev/ghosthand-computer-use on this Windows machine by following its AGENTS.md instructions for my current harness, run doctor + eval to verify, and tell me when to restart.
```

Your agent reads [`AGENTS.md`](AGENTS.md), installs `uv` + Python 3.13 + WinRT OCR, wires your harness config (with `.bak` backups), installs the 4 bundled Agent Skills, verifies `20/20` evals, and tells you when to reload.

---

## Or Do It Yourself in 30 Seconds (Windows 10 & 11)

```powershell
# 1. Install uv (skip if already installed)
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"

# 2. Clone & sync (Python 3.13 + native offline Windows OCR)
git clone https://github.com/swift0xdev/ghosthand-computer-use.git "$env:USERPROFILE\ghosthand-computer-use"
cd "$env:USERPROFILE\ghosthand-computer-use"
uv sync --extra ocr

# 3. Verify host + wire every detected AI harness & all 4 Agent Skills
uv run ghosthand doctor
uv run ghosthand init --target detected
```

Target specific harnesses explicitly:
```powershell
uv run ghosthand init -T agy -T opencode-cli -T claude -T zcode
```

Restart your IDE / CLI. Done. Full copy-paste JSON/TOML snippets for every client live in **[`docs/HOW_TO_USE.md`](docs/HOW_TO_USE.md)**.

---

## Why Nothing Else Comes Close

| | **GhostHand** | `open-computer-use` | `pi-computer-use` | `Windows-MCP` | `computer_use_ootb` |
|---|:---:|:---:|:---:|:---:|:---:|
| **Universal MCP (`stdio` + `HTTP`)** | **44 Tools** | Yes | Pi only | Yes | No |
| **Native COM UIA (`CacheRequest` STA)** | **3.1 ms** | PowerShell | Native helper | Uncached | No |
| **60 FPS Dynamic Island `STOP` + Arctic Frost HUD** | **4× SSAA** | No | No | No | No |
| **HumanInputShield + Single-Cursor Lock** | **Yes** | macOS only | No | No | No |
| **Immutable `state_id` + Structural Diff + `act_batch`** | **Yes** | No | Yes | No | No |
| **Per-Monitor V2 DPI (`0..1000`) + Multi-Monitor** | **Yes** | Partial | Partial | Partial | Single screen |
| **Offline `Windows.Media.Ocr` Fusion** | **13.3 ms** | No | No | No | No |
| **Chrome / Brave / Edge / Electron CDP + Shadow DOM** | **Yes** | No | Yes | DOM only | No |
| **Visual Password Redaction + Tamper-Evident Audit** | **Yes** | Partial | Partial | No | No |
| **Bundled Agent Skills (`SKILL.md` + MCP Resources)** | **4 Skills** | 1 Skill | No | No | No |
| **1-Command Harness Auto-Config (`ghosthand init`)** | **11 Harnesses** | Skill only | Pi only | Manual | No |

---

## Core Engineering

- **3 ms COM UIA Grounding:** Dedicated STA `UIAComWorker` with `CacheRequest`, ARIA tab preservation, `#32770` Save/Open dialog compaction, and lightweight browser tab metadata even in `content_only=True` mode.
- **60 FPS Arctic Frost VisualFX & Dynamic Island:** Per-pixel alpha layered Win32 overlay (`WDA_EXCLUDEFROMCAPTURE`), 4× SSAA Dynamic Island status bar with live clickable **`■ Stop`**, Obsidian-Cyan agent cursor, comet trail, click ripples, Target Lock-On brackets, and Keycap Toasts (`CTRL + T`).
- **HumanInputShield & Single-Cursor Clarity:** Hides the duplicate OS cursor and shields the desktop from accidental human bumps while the agent runs. Instant human override anytime via **`■ Stop`**, **`Esc × 2`**, or **`Ctrl+Alt+Shift+K`**.
- **90 Hz Bezier Motion + Spatial Choreography:** Smooth eased mouse trajectories, 110 Hz inertial scrolling, and visual cursor tracking even for keyboard shortcuts.
- **Hard Security Boundaries:** Password-manager & UAC blocklist (`1Password`, `Bitwarden`, `KeePass`, `consent.exe`, Lock Screen), automatic visual `[REDACTED]` password masking, SHA-256 hash-chained `.jsonl` audit logs, standalone HTML replay, and 5 policy presets (`observer-only`, `browser-only`, `ide-only`, `office-safe`, `unrestricted-local`).
- **4 Production Agent Skills:** Auto-installed into your harness and served via `ghosthand://skills` (`ghosthand`, `ghosthand-browser-mastery`, `ghosthand-speed-and-precision`, `ghosthand-error-recovery-and-safety`).

---

## Supported Harnesses (11 Clients + Aliases)

| Harness | CLI Flag / Alias | Config Written |
|---|---|---|
| **Antigravity (IDE / `agy` CLI)** | `antigravity` / `agy` | `~/.gemini/config/mcp_config.json` |
| **OpenCode (Desktop / `opencode-cli`)** | `opencode` / `opencode-cli` | `~/.config/opencode/opencode.json` |
| **Claude Code (IDE / `claude` CLI)** | `claude-code` / `claude` / `claude-cli` | `~/.claude.json` |
| **ZCode** | `zcode` | `~/.zcode/mcp.json` |
| **Freebuff** | `freebuff` | `~/.freebuff/mcp.json` |
| **Cursor** | `cursor` | `~/.cursor/mcp.json` |
| **OpenAI Codex CLI** | `codex` / `codex-cli` | `~/.codex/config.toml` |
| **Windsurf** | `windsurf` | `~/.codeium/windsurf/mcp_config.json` |
| **Claude Desktop** | `claude-desktop` | `%APPDATA%\Claude\claude_desktop_config.json` |
| **Cline (VS Code)** | `cline` | `%APPDATA%\Code\User\...\cline_mcp_settings.json` |
| **Zed** | `zed` | `%APPDATA%\Zed\settings.json` |

---

## Tool Profiles

- **`--profile compact` (11 tools):** `observe_desktop`, `list_windows`, `focus_window`, `launch_app`, `click`, `click_text`, `act_batch`, `type_text`, `press_keys`, `scroll`, `wait_for_idle`.
- **`--profile full` (44 tools):** Adds `inspect_element`, `hover`, `read_element_text`, `search_ui_elements`, `diff_last_states`, `zoom_region`, `find_visual_template`, `read_ocr`, `background_click`, `background_type`, `background_key`, `cdp_list_targets`, `cdp_action`, `cdp_tabs`, `cdp_diagnostics`, `cdp_wait_selector`, `app_action`, `wait_for_element`, `run_workflow`, `snap_window`, `manage_window`, `drag`, `execute_uia_action`, `list_monitors`, `list_virtual_desktops`, `clipboard_get`, `clipboard_set`, `set_policy_scope`, `get_policy_status`, `reset_killswitch`, `toggle_debug_hud`, `get_recent_events`, `get_session_stats`.

---

## Benchmarks

Measured live on Windows (`uv run ghosthand benchmark --iterations 3 --markdown`):

| Operation | Median | Min | Notes |
|---|---:|---:|---|
| `win32.enumerate_monitors` | **0.05 ms** | 0.03 ms | Multi-monitor DPI & work area |
| `win32.enumerate_windows` | **0.05 ms** | 0.04 ms | DWM Z-ordered scan |
| `uia.walk_and_prune` | **3.08 ms** | 2.87 ms | STA COM `IUIAutomation` + `CacheRequest` |
| `capture.som_render_50` | **8.74 ms** | 8.37 ms | 50 Set-of-Mark badges |
| `ocr.winrt_warm` | **13.29 ms** | 13.17 ms | Offline `Windows.Media.Ocr` |
| `capture.diff_frames_1080p` | **29.33 ms** | 29.06 ms | Block-grid + dHash diff |
| `capture.encode_webp_1600` | **93.66 ms** | 79.81 ms | 1080p -> 1600px WebP |

Deterministic Eval Suite (`uv run ghosthand eval --markdown`): **`20/20 (100.0%)`**.

---

## Development

```powershell
uv sync --extra dev --extra ocr
uv run ruff check src tests
uv run mypy src
uv run pytest -v
uv run ghosthand eval --markdown
```

**GhostHand Source-Available License v1.0 (Non-Compete)** — Free to use; no unauthorized redistribution, rebranding, or competing forks. See [`LICENSE`](LICENSE).
