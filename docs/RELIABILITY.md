# Reliability & Windows Edge-Case Guide

This guide documents Windows desktop automation boundaries, failure modes, and recovery procedures for `ghosthand-computer-use`.

## 1. Interactive Desktop vs Isolated Sessions
- Windows isolates `BitBlt` / screen DCs across desktops (`WinSta0\Default` vs services/sandboxes/locked screens).
- If `observe_desktop` reports `capture_warning: "BitBlt: Access is denied"`, run GhostHand inside an unlocked interactive user desktop session. UIA inspection still works even when screen DC capture is blocked.

## 2. UIPI & Elevated (Administrator) Windows
- Windows User Interface Privilege Isolation (UIPI) prevents non-elevated processes from sending `SendInput` or `PostMessageW` to Administrator windows (Task Manager, elevated PowerShell, installers).
- Either keep target windows at standard user integrity level, or launch your MCP host from an elevated terminal if automating administrative tools.

## 3. DPI Scaling & Multi-Monitor Coordinates
- GhostHand initializes `DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2` at process start.
- Always prefer semantic targets (`element_id`, `som_id`, `click_text`) over raw pixels; when using coordinates, use normalized `0..1000` space relative to `snapshot.reference_bounds`.

## 4. Human Takeover & Emergency Stop
- **Global Kill-Switch:** Press `Ctrl+Alt+Shift+K` at any time to immediately trip the abort latch.
- **Human Takeover Guardian:** Set `"enable_human_guardian": true` in `~/.ghosthand/config.json` to automatically pause automation whenever you physically move the mouse (`>=60px`) or type. Call `reset_killswitch` to resume.

## 5. Chrome / Edge / Electron CDP Debugging
- Launch Chromium/Electron apps with `--remote-debugging-port=9222` to enable `cdp_list_targets`, `cdp_action`, `cdp_tabs`, `cdp_wait_selector` (with Shadow DOM `>>>` piercing), and `cdp_diagnostics`.
