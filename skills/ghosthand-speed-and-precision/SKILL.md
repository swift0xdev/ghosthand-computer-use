---
name: ghosthand-speed-and-precision
description: High-velocity, low-latency, token-efficient Windows computer-use mastery playbook for GhostHand MCP. Covers tool tier selection, atomic act_batch chaining, exact schema cheat-sheets, DPI-safe coordinates, WinEvent UIA caching, and fast Unicode/clipboard typing. Load whenever executing multi-step desktop tasks with GhostHand to achieve maximum speed and first-try accuracy.
---

# GhostHand Speed & Precision — 10x Faster, First-Try Accurate Desktop Control

Use this skill to execute Windows computer-use workflows at **maximum speed**, **minimum token burn**, and **surgical accuracy** through the `ghosthand` MCP server.

---

## 1. The 4-Tier Velocity Hierarchy (Always Pick the Fastest Reliable Tier)

Before every action, pick the **highest-speed tier** that reliably accomplishes the step:

| Tier | Tools | Typical Latency | When to Use |
|---|---|---:|---|
| **Tier 0 — Native Driver / Protocol** | `app_action`, `cdp_action`, `cdp_tabs`, `manage_window`, `snap_window`, `clipboard_set`, `clipboard_get` | `5–330 ms` | Browser navigation/tabs, VS Code/Explorer/Terminal commands, window resize/maximize/snap, pasting large text (>200 chars), DevTools DOM control |
| **Tier 1 — Compound Atomic Batch** | `act_batch` | `1 MCP turn` for 3–8 steps | Any deterministic sequence (focus → shortcut → navigate → click → type → enter → scroll) — eliminates 5–10s of LLM round-trip wait! |
| **Tier 2 — Semantic Grounded Action** | `click(element_id=..., state_id=...)`, `click_text(text=...)`, `type_text(..., element_id=...)`, `execute_uia_action(...)` | `120–380 ms` | Interactive buttons, links, checkboxes, tabs, text fields present in `ui_tree` — auto-syncs cursor & verifies via event-driven early exit |
| **Tier 3 — Vision / OCR Surgical Fallback** | `observe_desktop(include_ocr=True)`, `read_ocr`, `zoom_region`, `find_visual_template`, normalized `click(x, y)` | `250–700 ms` | Custom canvases, games, PDF viewers, icon-only controls, or apps with missing/broken UIA accessibility trees |

---

## 2. Observation Speed & Token Discipline

`observe_desktop` is your primary sensor — using its flags smartly cuts latency by **3x** and token cost by **5x–10x**:

1. **Default to text-only UIA (`include_screenshot=False`) for intermediate steps:**
   - Navigating pages, locating buttons/links/inputs, reading search results, verifying form fills, or reading scrolled lists almost NEVER need an image!
   - `observe_desktop(include_screenshot=False, content_only=True)` returns clean semantic elements, values, URLs, focus state (`*FOCUSED*`), and normalized `@(x, y)` positions in `~240–450 ms` (or `<15 ms` on WinEvent UIA fast-cache hit!).
2. **Request screenshots (`include_screenshot=True, include_som=True`) ONLY when:**
   - Starting an unfamiliar app or visual layout task.
   - Verifying visual aesthetics, images, charts, canvas UI, or dialogs that lack clear UIA text.
   - Debugging why a click or scroll didn't produce the expected change.
3. **Use `diff_only=True` in waiting/monitoring loops:**
   - When polling for a build, download, or page load to finish, `observe_desktop(diff_only=True)` skips image encoding completely when nothing changed (`is_unchanged: true`).
4. **Even better than polling loops — use native event waiters:**
   - `wait_for_idle(idle_ms=200, max_wait_ms=1500)` waits cleanly on Windows `SetWinEventHook` quiescence.
   - `wait_for_element(query="Submit", control_type="Button", timeout_ms=3000)` waits until a specific button/label appears without burning LLM turns!
5. **Scope tightly with `hwnd=...` and `content_only=True`:**
   - Once you know the target window's `hwnd` from `list_windows()`, scope observations to that window so background apps never pollute your tree.

---

## 3. Exact MCP Tool Schema Cheat-Sheet (Zero Validation Errors)

Avoid wasting round-trips on wrong argument names! Always use these exact parameter signatures:

- **`manage_window`**: `manage_window(hwnd=12345, operation="maximize")`
  - Parameter is **`operation`** (NOT `action`!): `"minimize" | "maximize" | "restore" | "close" | "move_resize"`.
- **`app_action`**: `app_action(app_id="browser", action="navigate", params={"url": "https://..."})`
  - Parameter is **`app_id`** (NOT `app`!): `"browser" | "explorer" | "vscode" | "terminal" | "office"`.
  - Browser actions include: `"navigate"`, `"list_tabs"`, `"new_tab"`, `"close_tab"`, `"reopen_tab"`, `"next_tab"`, `"prev_tab"`, `"reload"`, `"find"`, `"get_downloads"`.
- **`focus_window`**: `focus_window(hwnd=12345)` OR `focus_window(process_name="brave.exe")` OR `focus_window(title_contains="GitHub")`.
- **`click`**: `click(element_id="e12", state_id="st_0001")` OR `click(som_id=5, state_id="st_0001")` OR `click(x=500, y=320, coord_space="normalized")`.
  - Pass `verify=False` ONLY when clicking rapidly in a known-safe sequence where you will verify at the end.
  - Pass `prefer_uia=False` when a web/Electron control ignores COM `InvokePattern` and needs a real hardware mouse click.
- **`type_text`**: `type_text(text="computer use", element_id="e8", state_id="st_0001", clear_first=True, press_enter=True)`.
- **`press_keys`**: `press_keys(keys="ctrl+t")` or `press_keys(keys="enter")`.
- **`scroll`**: `scroll(direction="down", amount=7, x=500, y=580, coord_space="normalized")` (also accepts `delta_y=-7` / `delta_x=...` aliases).
- **`act_batch`**: `act_batch(steps=[...], state_id="st_0001", reobserve=True, reobserve_content_only=True)`.
  - Supported step `op` values: `"click"` (honors `prefer_uia`), `"hover"`, `"scroll"`, `"type_text"` (supports optional `element_id` + `clear_first`), `"press_keys"`, `"navigate"`, `"focus_window"`, `"manage_window"` (`minimize`/`maximize`/`restore`), `"sleep"` / `"wait_ms"`.
  - When `reobserve=True`, `act_batch` returns the fresh `ui_tree`, `foreground_window`, `browser_tabs`, and `cdp_available` directly inside `details` — **do NOT follow `act_batch(reobserve=True)` with a redundant `observe_desktop` call!**
- **`click_text`**: `click_text(text="Save", control_type="Button", use_ocr_fallback=True)` — one-shot observe + resolve + click without a separate `observe_desktop` turn!
- **`inspect_element`**: `inspect_element(element_id="e12", state_id="st_0001", include_crop=True)` — zoom into one element's full properties, children, text, and cropped screenshot.
- **`read_element_text`**: `read_element_text(element_id="e20", state_id="st_0001")` — instant full text extraction from editors/terminals/documents via COM `TextPattern`.

---

## 4. Coordinate Space & High-DPI Precision (100% / 125% / 150% / 200% DPI)

Windows monitors frequently run at 125% (120 DPI), 150% (144 DPI), or 200% (192 DPI) scaling, plus multi-monitor setups can have negative X/Y offsets.

### Rules for Zero Coordinate Drift
1. **Prefer `element_id` or `som_id` first** — GhostHand computes exact physical screen coordinates directly from COM UIA bounding boxes.
2. **When using coordinates, ALWAYS use `coord_space="normalized"` (`0..1000`):**
   - Every `@(x, y)` printed in `ui_tree` is **already normalized `0..1000`** relative to `reference_bounds`.
   - `click(x=405, y=561, coord_space="normalized")` automatically translates through monitor DPI and `reference_bounds` with `<= 1px` error.
3. **Never mix screenshot pixel coordinates with physical screen coordinates:**
   - Remember screenshots are scaled down to `max_dimension=1600`. If reading visually from a screenshot, estimate in `0..1000` normalized percentages (e.g., center = `(500, 500)`, top-right quarter = `(750, 250)`) OR use `zoom_region(x1, y1, x2, y2)` which draws a precision sub-grid!

---

## 5. Fast Unicode, Multilingual & Bulk Text Entry

- **Short/medium text (`<= 250 chars`)**: `type_text(...)` sends layout-independent `KEYEVENTF_UNICODE` scancodes — works reliably for English, Arabic (`مرحبا`), French accents (`é à ç`), symbols, and emojis regardless of whether Windows is set to QWERTY, AZERTY, or Arabic keyboard layout!
- **Large text blocks (`> 250 chars`, code files, multi-line prompts)**:
  1. `clipboard_set(text="<full text>")`
  2. Focus target field and `press_keys("ctrl+v")`
  - Completes in `<20 ms` instead of typing character-by-character!
- **Replacing existing text cleanly**: ALWAYS pass `clear_first=True` on `type_text`, or `ctrl+a` + `backspace`, so new text doesn't append onto existing field contents.

---

## 6. Clean Full-Screen Workspace, VisualFX Continuity & Instant Control Handoff

GhostHand automatically activates its 60 FPS Arctic Frost borders, luxury top-center Dynamic Island HUD with clickable **`■ STOP`** button, single Obsidian-Cyan cursor (hiding the native OS cursor so there are never double cursors), Target Lock-On brackets, Keycap Toasts, and Human Input Lock Shield whenever you execute tools — staying seamlessly lit across all LLM thinking turns without flickering!

- **Clear distracting windows at task start**: Inspect `list_windows()` and **minimize** unrelated open windows (including host IDEs like `Antigravity.exe` or side-by-side terminals) using `{"op": "manage_window", "hwnd": ..., "operation": "minimize"}` in your opening `act_batch` — NEVER `close` them — and maximize your target app so it fills 100% of the screen cleanly.
- **Do NOT manually call `toggle_debug_hud(enabled=True)`** unless the user asks to switch themes (`arctic_frost`, `neon_cyan`, `obsidian_pulse`) or enable the SoM debug overlay.
- **MANDATORY INSTANT HANDOFF AT TASK END**: The moment your final verification step finishes, **ALWAYS call**:
  ```json
  toggle_debug_hud(enabled=False, mode="visual_fx")
  ```
  This immediately releases the Human Input Lock Shield, restores the native Windows cursor, and cleanly shuts down the Arctic Frost overlay so the user regains full mouse & keyboard control in `0ms`!
- **Let the cursor stay visible and informative**: Prefer semantic `click`, `hover`, `press_keys`, `scroll`, and `app_action` — GhostHand automatically glides the single Obsidian-Cyan cursor smoothly to every clicked element, shortcut target, and typing caret.
- **Use `background_click` / `background_type` / `background_key`** ONLY when the user explicitly requests silent background control without disturbing their active foreground window or mouse cursor.

---

## 7. Quick Speed Audit Before Calling Tools

Ask yourself in 1 second before every tool call:
1. Can I combine the next 2–5 deterministic steps into **one `act_batch`**?
2. Do I actually need a screenshot on this `observe_desktop`, or is `include_screenshot=False, content_only=True` enough?
3. Is there a Tier-0 native driver (`app_action`, `manage_window`, `snap_window`, `cdp_action`, `clipboard_set`) that skips 3 clicks?
4. Did I verify exact parameter names (`operation` on `manage_window`, `app_id` on `app_action`)?
