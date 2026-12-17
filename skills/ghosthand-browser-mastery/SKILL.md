---
name: ghosthand-browser-mastery
description: Master playbook for controlling Chrome, Brave, Edge, Firefox, and Electron apps via GhostHand MCP with zero navigation hijacks, zero focus-steal bugs, CDP-first acceleration, and clean tab management. Load whenever automating web browsers, searching websites, navigating URLs, scrolling web pages, or interacting with web apps through GhostHand.
---

# GhostHand Browser Mastery — Zero-Mistake Web & Electron Automation

Use this skill whenever operating a desktop web browser (Brave, Chrome, Edge, Firefox, Arc, Vivaldi) or Electron app (VS Code, Discord, Slack, Notion, Obsidian) via the `ghosthand` MCP server.

---

## 1. Golden Rule #1 — Defeating Omnibox Autocomplete & History Hijacks

**The #1 browser automation bug:** Typing a bare domain like `github.com` or `https://github.com` into a user's real browser address bar and pressing `Enter` often triggers **inline history/bookmark autocomplete** — silently redirecting you to a stale OAuth callback, login redirect, or past subpage (e.g., `github.com` autocompleting to `lovable.dev/login?redirect=...github...` or `github.com/old-repo`).

### Mandatory Navigation Protocol
1. **ALWAYS prefer `app_action` for URL navigation:**
   ```json
   app_action(app_id="browser", action="navigate", params={"url": "https://github.com/explore"})
   ```
   - When CDP is active, this calls `Page.navigate` directly (`<25ms`, 0% chance of autocomplete!).
   - When falling back to Win32, GhostHand atomically focuses the browser, presses `Ctrl+L`, sends `BackSpace` to wipe any highlighted autocomplete suggestion, verifies focus, types the exact URL, and presses `Enter`.
2. **If you MUST navigate via `type_text` / `act_batch`:**
   - **Always include scheme + explicit path or trailing slash**: use `https://github.com/` or `https://github.com/search?q=computer+use&type=repositories` instead of bare `github.com`.
   - **Always clear first**: pass `clear_first=True` (or press `ctrl+l` followed by `backspace` before typing).
   - **Check for inline autocomplete**: if a site has a known direct path (`/explore`, `/search?q=...`, `/trending`), navigate directly to that path — browser inline autofill rarely overrides an explicit path!
3. **ALWAYS verify landing URL & title before continuing:**
   - Call `observe_desktop(include_screenshot=False, content_only=True)` after navigation and inspect:
     - `foreground_window.title`
     - `Document "..." val="https://..."` in `ui_tree`
   - If the browser landed on a redirect, login wall, or unintended history match, immediately recover with `app_action(app_id="browser", action="navigate", params={"url": "<exact_target_url>"})` — NEVER blindly click or type onto the wrong page!

---

## 2. Golden Rule #2 — Focus-Stealing Web Pages & Auto-Focused Inputs

Many modern SPAs (login screens, search engines, Notion, Slack, Jira, Lovable) run JavaScript `element.focus()` 200–800ms after load, stealing keyboard focus straight out of the browser's Address Bar or search dialog.

### How to Prevent Focus-Steal Failures
- **Never click the address bar and then wait across separate turns before typing.** By the next LLM turn, the webpage may have stolen focus back to an `<input type="email">`!
- **Atomic focus + type**:
  - For URL navigation: use `app_action(app_id="browser", action="navigate", params={"url": "..."})` or `act_batch([{"op": "navigate", "url": "..."}])`.
  - For page inputs: pass `element_id` + `state_id` directly to `type_text(text="...", element_id="e38", state_id="st_0001", clear_first=True, press_enter=True)` so GhostHand clicks/sets value atomically under one `InputLock`.
- **Inspect `*FOCUSED*` in `ui_tree`:** Before calling `type_text` without an `element_id`, verify the intended input actually bears `*FOCUSED*` in the latest snapshot.

---

## 3. Golden Rule #3 — Clean Full-Screen Workspace, Browser Detection & Tab Hygiene

Never hardcode `launch_app(target="chrome")` without checking what browser the user actually runs, and **never leave distracting side-by-side windows cluttering the screen**!

### Startup Checklist (Always Do This First!)
1. Call `list_windows()` first. Look for running browsers (`brave.exe`, `chrome.exe`, `msedge.exe`, `firefox.exe`, `arc.exe`, `vivaldi.exe`) AND note all unrelated visible windows (including the host IDE like `Antigravity.exe`, `Code.exe`, terminals, chat windows, etc.).
2. **Tidy the workspace so the browser gets 100% full-screen focus:**
   - **Minimize** all unrelated non-minimized visible windows via `manage_window(hwnd=..., operation="minimize")` (or inside your opening `act_batch` using `{"op": "manage_window", "hwnd": ..., "operation": "minimize"}`) — **NEVER `close` user windows!**
   - This is especially crucial on tiling window managers (GlazeWM, Komorebi, FancyZones), where leaving `Antigravity.exe` open side-by-side cuts the browser to half-screen width and hides layout columns!
   - Then maximize and focus the browser (`{"op": "manage_window", "hwnd": browser_hwnd, "operation": "maximize"}`, `{"op": "focus_window", "hwnd": browser_hwnd}`).
3. **Preserve the user's open tabs:**
   - Open a **fresh tab** (`press_keys("ctrl+t")` or `app_action(app_id="browser", action="new_tab")`) instead of overwriting their active tab (which may be a video, unsaved form, or active workspace).
4. **Only launch a new browser if none is open:**
   - Try installed candidates in order or check `executable_path` from past windows; pass the starting URL in `args=["https://..."]`.
5. **Never close user tabs (`ctrl+w`) unless you opened that specific tab yourself.**
6. **Mandatory Clean Finish:** When the browser task is complete, call `toggle_debug_hud(enabled=False, mode="visual_fx")` so GhostHand immediately releases human input lock, restores the native Windows cursor, and smoothly fades out the Arctic Frost overlay!

---

## 4. CDP-First Acceleration, `cdp_available`, `browser_tabs` & Downloads Inspection

GhostHand's `observe_desktop` reports **both** `"prefers_cdp": true` AND `"cdp_available": true/false` (live cached probe!) PLUS `"browser_tabs"` even when `content_only=True`!

### Decision Tree
1. **Check `cdp_available` directly** (no wasted `cdp_list_targets()` calls when `cdp_available` is `false`!):
   - **If `cdp_available: true`**: Use `cdp_action` (`click`, `fill`, `evaluate`, `query`, `navigate`, `get_text`) + `cdp_tabs` + `cdp_wait_selector`. It pierces Shadow DOM, ignores viewport occlusion, and runs in `<30ms`!
   - **If `cdp_available: false`**: Proceed directly with GhostHand's native UIA + SendInput workflow — do NOT keep polling `cdp_list_targets()`.
2. **In UIA mode on browsers, ALWAYS use `content_only=True` once you don't need the toolbar:**
   ```json
   observe_desktop(include_screenshot=False, content_only=True)
   ```
   - Strips 30–60 extension/bookmark/toolbar buttons from `ui_tree` while **preserving all in-page ARIA tabs** (e.g. YouTube channel `Videos` / `Shorts` / `Playlists` tabs!) AND returning lightweight `browser_tabs` metadata so you immediately spot spam popup tabs (`"Domain blocked - Brave"`)!
   - Use `app_action(app_id="browser", action="list_tabs")` and `app_action(app_id="browser", action="close_tab")` to inspect and close popup tabs cleanly.
3. **Verifying Real File Downloads (Never Fall for HTML5 `<video>` `Ctrl+S` Partial Buffers!):**
   - If clicking a "Download" link opens a raw video stream inside a browser `<video>` player tab (e.g. `googlevideo.com/videoplayback`), **NEVER rely on `Ctrl+S`** — browsers often only save the initial ~2 MiB buffered streaming range chunk! Close that tab and use a real download link or alternate downloader.
   - Always verify downloads natively with:
     ```json
     app_action(app_id="browser", action="get_downloads", params={"limit": 5})
     ```
     It returns file names, exact MB sizes, `is_in_progress` (`.crdownload`/`.part`), and automatically flags suspicious `<3 MiB` truncated video chunks — zero PowerShell needed!

---

## 5. Handling Popups, Cookie Banners & Sign-In Walls

Real-world websites frequently stack blocking overlays over content:
- Cookie consent dialogs (`Accept all`, `Reject all`, `Tout accepter`, `I agree`)
- Browser-switch nags (`Choisissez Chrome` / `Ne pas utiliser Chrome` / `Stay signed out`)
- Newsletter / signup modals (`Close`, `No thanks`, `×`, or pressing `Esc`)

### Fast Dismissal Playbook
1. Check `ui_tree` for `Dialog`, nested `Window`, or buttons matching `Accept`, `Reject`, `Dismiss`, `Close`, `Not now`, `Ne pas utiliser`, `Skip`.
2. Click the dismiss button via `click(element_id=..., state_id=...)` OR send `press_keys("esc")` for lightbox modals.
3. **Never click `Download Chrome` / `Install` / ad banners** — verify the element's `val="https://..."` hyperlink URL in `ui_tree` before clicking ambiguous links!

---

## 6. High-Speed Search & Smooth Precision Scrolling

### Fastest Ways to Search on Major Sites
| Scenario | Best Approach | Why |
|---|---|---|
| Known search URL pattern (GitHub, YouTube, Wikipedia, Reddit, Google) | `app_action("browser", "navigate", {"url": "https://github.com/search?q=computer+use&type=repositories"})` | 1 call, 0 autocomplete bugs, 0 modal focus bugs |
| Testing/demonstrating interactive search UI | Locate search trigger (`Open quick search dialog` / `Edit "Search"`) → `click(element_id=...)` → `type_text(text="...", press_enter=True)` | Clean visible choreography + verified UI reaction |
| Quick keyboard search shortcut | Press `/` (GitHub, YouTube, Reddit) or `ctrl+k` (Docs, Slack, Discord, Notion) → verify search input opened → `type_text(..., press_enter=True)` | GhostHand's Spatial Tracker glides cursor straight to the search trigger |

### Precision Scrolling Rules
- **Always aim the cursor inside a neutral gutter of the scrollable pane**, NOT over a left sidebar, sticky header, or interactive usernames/links that trigger hover profile cards (X.com, GitHub, Reddit, LinkedIn)!
  - Good default on maximized web feeds: `x=615, y=580, coord_space="normalized"` (neutral right-side feed gutter avoids accidental hover cards).
- **Use smooth, calibrated scroll amounts**:
  - At **125%–150% Windows DPI** (120–144 DPI) on Chromium: `amount=4` or `amount=5` scrolls roughly **half a viewport** cleanly on media-heavy feeds (X.com, GitHub, YouTube) without overshooting tall cards, whereas `amount=7` jumps roughly a **full viewport**.
  - On heavy SPAs (X.com, Notion, Gmail), prefer `{"op": "wait_until_gone", "query": "Loading", "timeout_ms": 5000}` or `{"op": "wait_for_element", "query": "...", "timeout_ms": 5000}` inside `act_batch` instead of blind 3-second `wait_ms` sleeps!
  - Long page jump: chain 2–3 scrolls in `act_batch` or send `press_keys("pagedown")` / `press_keys("end")` when jumping straight to the footer.
- **Keep normalized `reference_bounds` consistent**: Passing `hwnd=...` to `observe_desktop` or `act_batch` scopes `0..1000` normalized coordinates to that window's bounds; omitting `hwnd` scopes them to the full monitor (which lets `reobserve` follow focus onto modal dialogs). Always check `reference_bounds` in the response when mixing explicit coordinates across states.
- **Verify scroll actually moved**: Compare visible items in `observe_desktop(include_screenshot=False, content_only=True)` before and after scrolling. If items didn't move:
  1. Your `(x, y)` was over a non-scrolling sidebar or fixed header — shift `x` toward the scrollable column (e.g. `x=550, y=600`).
  2. Or the page reached the bottom (`Next Page` / pagination links visible).
  3. Or focus is locked inside a modal — press `esc` or click neutral background inside the main container first.

---

## 7. Compound Browser Workflows with `act_batch` (1-Turn Speed)

Whenever steps are deterministic and don't require inspecting intermediate DOM state, batch them into **one** `act_batch` call to eliminate 3–8 seconds of LLM round-trip latency:

```json
act_batch(
  steps=[
    {"op": "focus_window", "hwnd": 8979524},
    {"op": "press_keys", "keys": "ctrl+t"},
    {"op": "wait_ms", "ms": 150},
    {"op": "navigate", "url": "https://github.com/search?q=computer+use&type=repositories"},
    {"op": "wait_ms", "ms": 1400},
    {"op": "scroll", "direction": "down", "amount": 7, "x": 500, "y": 580}
  ],
  reobserve=true
)
```

---

## 8. Browser Anti-Patterns (Never Do These)

- **DON'T** type bare `github.com` into a user's address bar without clearing autocomplete.
- **DON'T** call `launch_app("chrome")` before checking `list_windows()` — the user may be running Brave, Edge, or Firefox.
- **DON'T** request full screenshots on every scroll step when `ui_tree` (`include_screenshot=False, content_only=True`) already lists every repo title, star count, description, and URL cleanly.
- **DON'T** scroll at `(0, 0)` or without checking which column scrolls.
- **DON'T** forget to check `val="..."` and `foreground_window.title` after navigation to confirm you actually landed on the target page.
