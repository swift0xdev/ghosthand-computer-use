# GhostHand MCP Tools Reference (40 Tools)

## `compact` Profile (10 Core Tools)
- `observe_desktop` — Parallel state-scoped snapshot (`state_id`, `app_family`, pruned UIA + OCR fusion, visual password redaction, `diff_only` delta mode).
- `list_windows` — Z-ordered DWM window enumeration with DPI & Virtual Desktop status.
- `focus_window` — Reliable foreground restoration & focus.
- `launch_app` — Safe Windows app/URL/URI launcher with HWND wait.
- `click` — Semantic (`element_id`/`som_id` + UIA Invoke fallback to SendInput) or normalized `0..1000` click.
- `click_text` — One-shot semantic click resolving across COM UIA -> offline WinRT OCR.
- `type_text` — `ValuePattern` or layout-independent `KEYEVENTF_UNICODE` typing.
- `press_keys` — Hardware scancode keys and chords (`ctrl+shift+p`, `alt+tab`, etc.).
- `scroll` — Vertical/horizontal scroll at element or coordinate.
- `wait_for_idle` — Wait until Windows UI events settle.

## `full` Profile (All 40 Tools)
Adds:
- **Search, Drag & UIA:** `search_ui_elements`, `drag`, `execute_uia_action`, `wait_for_element`, `run_workflow`
- **Precision Vision & OCR:** `zoom_region`, `find_visual_template`, `read_ocr`
- **Non-Intrusive Background:** `background_click`, `background_type`, `background_key`
- **Browser / Electron CDP:** `cdp_list_targets`, `cdp_action`, `cdp_tabs`, `cdp_diagnostics`, `cdp_wait_selector`
- **Native App Packs:** `app_action` (`vscode`, `browser`, `terminal`, `explorer`, `settings`)
- **Windows, Monitors & Clipboard:** `snap_window`, `manage_window`, `list_monitors`, `list_virtual_desktops`, `clipboard_get`, `clipboard_set`
- **State, Policy, Telemetry & HUD:** `diff_last_states`, `set_policy_scope`, `get_policy_status`, `reset_killswitch`, `toggle_debug_hud`, `get_recent_events`, `get_session_stats`
