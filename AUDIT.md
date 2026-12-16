# GhostHand Computer Use — Production Codebase & Security Audit Report

Comprehensive Principal Architecture, Reliability, Performance, and Security Engineering Audit of `ghosthand-computer-use` (v0.4 Hardened Edition).

---

## 1. Repository Architecture Overview

`ghosthand-computer-use` is a Windows-native Computer-Use Model Context Protocol (MCP) server built on Python 3.13 (`ctypes`, `comtypes`, `mss`, `Pillow`, `mcp`, `pydantic`, `websockets`, `starlette`, `uvicorn`, `typer`, `rich`) paired with a zero-dependency TypeScript `npx` launcher (`packages/cli`) and an agent instruction skill (`skills/ghosthand/SKILL.md`).

```
MCP Clients (OpenCode, Freebuff, Claude Code/Desktop, Cursor, Windsurf, Cline, Codex CLI, Zed)
        │  stdio JSON-RPC  /  loopback Streamable HTTP
        ▼
┌────────────────────────────────────────────────────────────────────────────┐
│ ghosthand.mcp (server.py, tools.py, profiles.py, resources.py)             │
│  • Profiles: compact (11 tools) / full (44 tools) + 4 resources + 2 prompts│
│  • _guarded_execute: KillSwitch → HumanTakeoverGuardian → Policy → Audit   │
└───────┬───────────────────────┬────────────────────────┬───────────────────┘
        │                       │                        │
        ▼                       ▼                        ▼
┌───────────────────┐  ┌─────────────────────┐  ┌────────────────────────────┐
│ Grounding & State │  │ Actuation & Drivers │  │ Safety, Studio & Telemetry │
│ • DesktopObserver │  │ • MouseController   │  │ • PolicyEngine (immutable  │
│   (parallel UIA + │  │ • KeyboardController│  │   operator baseline)       │
│    capture)       │  │ • ActionVerifier    │  │ • KillSwitch (Win32 hotkey │
│ • StateStore ring │  │ • BackgroundCtrl    │  │   + hardware latch)        │
│ • COM STA UIA     │  │   (PostMessageW)    │  │ • HumanTakeoverGuardian    │
│   (CacheRequest)  │  │ • 5 AppDrivers      │  │ • Visual & JSONL Redactor  │
│ • WinRT Offline   │  │   (VSCode, Browser, │  │ • Starlette Web Studio     │
│   OCR + Fusion    │  │    Terminal,        │  │   (CSRF/Origin/Host guard) │
│ • Vision (SoM,    │  │    Explorer,        │  │ • Win32 Layered Debug HUD  │
│   Zoom, Matcher)  │  │    Settings)        │  │ • SessionRecorder + HTML   │
│ • CDP Bridge      │  │ • WorkflowEngine    │  │   Replay + 20-Case Evals   │
└───────────────────┘  └─────────────────────┘  └────────────────────────────┘
```

### Execution Flow
1. **Observation**: `DesktopObserver.observe` (`src/ghosthand/state/observer.py`) enables Per-Monitor V2 DPI awareness, determines reference bounds, and runs the dedicated STA COM `IUIAutomation` `CacheRequest` walk (`src/ghosthand/uia/walker.py`) in parallel with `CaptureEngine` (`src/ghosthand/capture/engine.py`).
2. **Pruning & Multi-Modal Fusion**: Raw UIA nodes are filtered by app-family noise rules (`uia/adapters.py`, `uia/pruner.py`), sensitive credentials are masked, optional offline `Windows.Media.Ocr` boxes are fused into synthetic `#som_id` interactive elements (`grounding/fusion.py`), sensitive screen regions are blurred (`policy/redactor.py`), and an immutable `UIStateSnapshot` with a monotonic `state_id` (`st_0001`, ...) is recorded in `StateStore` (`state/store.py`).
3. **Guarded Execution**: Every state-changing tool passes through `_guarded_execute` (`mcp/tools.py:186-225`), checking the hardware `KillSwitch`, `HumanTakeoverGuardian`, `PolicyEngine` process/window/region/shortcut/launch constraints, and `InputLock` before dispatching UIA patterns (`uia/patterns.py`), Win32 `SendInput` (`input/mouse.py`, `input/keyboard.py`), background `PostMessageW` (`background/controller.py`), or loopback CDP commands (`cdp/client.py`, `cdp/inspector.py`).

---

## 2. Files and Modules Audited

All repository modules, configurations, scripts, packaging manifests, and tests were inspected line by line:

- **Core & Configuration**: `pyproject.toml`, `src/ghosthand/__init__.py`, `src/ghosthand/__main__.py`, `src/ghosthand/config.py`, `src/ghosthand/errors.py`, `src/ghosthand/types.py`
- **Win32 Native Layer (`src/ghosthand/win32/`)**: `api.py`, `dpi.py`, `monitors.py`, `windows.py`, `launcher.py`, `clipboard.py`, `events.py`, `virtual_desktop.py`
- **Capture & Vision (`src/ghosthand/capture/`, `src/ghosthand/vision/`)**: `engine.py`, `diff.py`, `som.py`, `encoder.py`, `zoom.py`, `matcher.py`
- **UI Automation, OCR & Grounding (`src/ghosthand/uia/`, `ocr/`, `grounding/`)**: `com.py`, `walker.py`, `pruner.py`, `search.py`, `patterns.py`, `adapters.py`, `winrt_ocr.py`, `fusion.py`
- **Browser CDP Bridge (`src/ghosthand/cdp/`)**: `discovery.py`, `client.py`, `inspector.py`
- **Input & Background (`src/ghosthand/input/`, `background/`)**: `scancodes.py`, `mouse.py`, `keyboard.py`, `verifier.py`, `controller.py`
- **State, Workflows & App Drivers (`src/ghosthand/state/`, `workflows/`, `apps/`)**: `store.py`, `diff.py`, `observer.py`, `workflows/engine.py`, `apps/{base,vscode,browser,terminal,explorer,settings}.py`
- **Policy, Overlay, Session, Studio & Evals**: `policy/{rules,lock,killswitch,redactor,guardian}.py`, `overlay/hud.py`, `session/{recorder,replay}.py`, `dashboard/{app,studio}.py`, `evals/suite.py`
- **MCP Server & CLI**: `mcp/{server,tools,profiles,resources}.py`, `cli/{main,harnesses,doctor,benchmark}.py`
- **TypeScript `npx` Package (`packages/cli/`)**: `package.json`, `tsconfig.json`, `src/{index,launcher,harnesses}.ts`
- **Test Suite (`tests/`)**: 3 live Windows integration test modules + 19 unit/regression test modules (56 total tests).

---

## 3. Findings by Severity (Affected File & Exact Location)

### CRITICAL Severity

| ID | Finding | Affected Location(s) | Status |
|---|---|---|---|
| **C-01** | **Web Studio Drive-By CSRF, DNS Rebinding, Cross-Origin WebSocket & Stored DOM XSS**: Unauthenticated REST endpoints (`POST /api/workflow/run`, `POST /api/policy`, `POST /api/killswitch/reset`, `POST /api/observe`) and `/ws/live` lacked `Host`, `Origin`, `Sec-Fetch-Site`, custom-header CSRF, and Bearer-token checks; `studio.py` interpolated unescaped session event strings into `innerHTML`. | `src/ghosthand/dashboard/app.py:74-148, 310-332`, `src/ghosthand/dashboard/studio.py:152-246`, `src/ghosthand/cli/main.py:257-288` | **Fixed** |
| **C-02** | **MCP Sandbox Widening & Hardware Kill-Switch Self-Reset**: An untrusted or prompt-injected MCP model could call `set_policy_scope(allowed_processes=[], dry_run=False)` to erase operator CLI `--dry-run` / `--allow-process` sandboxes, and call `reset_killswitch()` after a human pressed `Ctrl+Alt+Shift+K`. | `src/ghosthand/policy/rules.py:101-171`, `src/ghosthand/policy/killswitch.py:18-63`, `src/ghosthand/mcp/tools.py:1158-1228` | **Fixed** |
| **C-03** | **Launcher, Explorer, Settings & Template UNC / Interpreter / Policy Bypasses**: `launch_app` ignored `PolicyEngine.allowed_processes`/`blocked_processes`, allowed UNC paths (`\\host\share`) and shell/LOLBin interpreters (`powershell.exe`, `cmd.exe`, `mshta.exe`, `rundll32.exe`); `ExplorerDriver.navigate_path` typed unvalidated strings into `Alt+D` (where typing `cmd.exe` or `\\host\share` executes binaries/SMB); `find_visual_template` opened arbitrary UNC paths without closing `Image.open`. | `src/ghosthand/policy/rules.py:172-236`, `src/ghosthand/win32/launcher.py:102-135`, `src/ghosthand/apps/explorer.py:33-63`, `src/ghosthand/apps/settings.py:47-57`, `src/ghosthand/mcp/tools.py:1415-1438, 1770-1785` | **Fixed** |

### HIGH Severity

| ID | Finding | Affected Location(s) | Status |
|---|---|---|---|
| **H-01** | **Guaranteed Tuple-Unpack Crash in `inspect_element(include_crop=True)`**: Unpacked 3 values (`img, ref, _ = rt.capture.capture_rect(elem.bounds)`) from `CaptureEngine.capture_rect` (`capture/engine.py:22`), which returns a 2-tuple `(img, elapsed_ms)`. Every `include_crop=True` call failed with `ValueError`. | `src/ghosthand/mcp/tools.py:1968-1976` | **Fixed** |
| **H-02** | **CDP WebSocket SSRF, Localhost Port Scanning, `target_id` Path Traversal & Unsafe Schemes**: `CDPClient` and `CDPInspector` connected to arbitrary external `ws://`/`wss://` hosts and arbitrary local ports; `CDPTabManager` interpolated unvalidated `target_id` into `/json/activate/{target_id}`; `navigate`/`new_tab` accepted `javascript:` and `file://` URLs; `set_file_input` accepted UNC paths. | `src/ghosthand/cdp/client.py:20-73, 159-203`, `src/ghosthand/cdp/inspector.py:86-160, 250-277`, `src/ghosthand/mcp/tools.py:1096-1110, 1565-1635` | **Fixed** |
| **H-03** | **Destructive-Shortcut Modifier Alias Evasion**: `_normalize_chord` checked literal `"alt"`/`"win"`/`"ctrl"`, allowing `"LAlt+F4"`, `"RAlt+F4"`, `"RWin+L"`, `"Super+R"`, or `"LCtrl+RAlt+Delete"` to evade `block_destructive_shortcuts`. | `src/ghosthand/policy/rules.py:22-37, 73-88` | **Fixed** |
| **H-04** | **Stuck OS Modifier Keys on Mid-Chord Exception**: `KeyboardController.press_chord` and `press_key` pressed keys down without a `try ... finally:` release block; any `SendInput` UIPI error mid-chord left `Ctrl`/`Alt`/`Shift`/`Win` permanently stuck down in Windows input state. | `src/ghosthand/input/keyboard.py:133-167` | **Fixed** |
| **H-05** | **Plaintext Credential Leak on Non-Password Sensitive Controls**: Controls named `"API Key"`, `"Access Token"`, `"Secret"`, or `"CVV"` without the Win32 `ES_PASSWORD` bit were blurred in screenshots (`redactor.py`), yet leaked in plaintext via `prune_uia_nodes`, `read_element_text_pattern`, `inspect_element`, and `zoom_region`. | `src/ghosthand/uia/pruner.py:146-177`, `src/ghosthand/uia/patterns.py:181-190`, `src/ghosthand/mcp/tools.py:1375-1380, 1945-1976` | **Fixed** |

### MEDIUM Severity

| ID | Finding | Affected Location(s) | Status |
|---|---|---|---|
| **M-01** | **Unbounded `ctypes.wstring_at` Heap Read & Untyped 64-Bit `HDESK` Calls**: `clipboard.py` called `ctypes.wstring_at(ptr)` without bounding by `GlobalSize(handle)`; `doctor.py` and `test_win32_capture.py` called untyped `ctypes.WinDLL("user32").GetUserObjectInformationW`, truncating 64-bit `HDESK` handles to 32-bit `c_int`. | `src/ghosthand/win32/api.py:468-484`, `src/ghosthand/win32/clipboard.py:25-49`, `src/ghosthand/win32/dpi.py:61-77` | **Fixed** |
| **M-02** | **Per-Call COM Allocation Storm in `VirtualDesktopBridge`**: Called `CoInitialize()` + `CoCreateInstance(CLSID_VIRTUAL_DESKTOP_MANAGER)` twice per window on every `enumerate_windows()` call (60–100 COM instantiations per observation). | `src/ghosthand/win32/virtual_desktop.py:45-95` | **Fixed** |
| **M-03** | **TypeScript Invalid `\Z` Regex, Unescaped TOML Quotes & Missing JSONC Support**: `packages/cli/src/harnesses.ts` used `\Z` inside JavaScript `RegExp` (which matches literal `'Z'` in JS rather than end-of-string), failed to escape `"` in `args`, lacked `serverName` validation (TOML header injection), and failed on JSONC comments in Zed/OpenCode configs. Python `cli/harnesses.py` also lacked quote escaping in `args_toml` and `server_name` validation. | `packages/cli/src/harnesses.ts:101-178`, `src/ghosthand/cli/harnesses.py:16-36, 222-246` | **Fixed** |
| **M-04** | **Uncached WinRT `OcrEngine`, Unvalidated BCP-47 Tag & Pipe Leak**: `WinRTOCREngine` recreated `Windows.Media.Ocr.OcrEngine` on every frame, accepted arbitrary `language` strings without BCP-47 regex validation, and terminated PowerShell without `wait()` or closing `stdin`/`stdout`/`stderr` pipes. | `src/ghosthand/ocr/winrt_ocr.py:15-17, 40-75, 145-155, 232-270` | **Fixed** |
| **M-05** | **Improper `WM_QUIT` Dispatch & Unchecked GDI Handles in `DebugHUD`**: `_wndproc` called `PostMessageW(None, WM_QUIT, ...)` on `WM_DESTROY` instead of `PostQuitMessage(0)`, and selected/deleted GDI pens without `try ... finally:` guards. | `src/ghosthand/overlay/hud.py:87-89, 164-209` | **Fixed** |
| **M-06** | **Undeclared Direct Runtime Dependencies & Unauthenticated Remote HTTP Bind**: `starlette` and `uvicorn` were imported directly by `ghosthand.dashboard` and `ghosthand.cli.main` without being declared in `pyproject.toml`; `serve(transport="streamable-http", host="0.0.0.0")` allowed unauthenticated LAN exposure by default; `AppDriver.ensure_target_focused` returned `None` when no matching app window existed in live mode, risking blind input into foreground windows. | `pyproject.toml:45-50`, `src/ghosthand/mcp/server.py:69-85`, `src/ghosthand/apps/base.py:46-59` | **Fixed** |

### LOW Severity

| ID | Finding | Affected Location(s) | Status |
|---|---|---|---|
| **L-01** | **Unused Native DLL Loads & Dead Variables**: `win32/api.py` eagerly loaded `psapi.dll` and `ole32.dll` despite zero references; `capture/encoder.py` computed unused `fmt_upper`; `cli/main.py` had stale tool/eval counts in CLI help strings. | `src/ghosthand/win32/api.py:8-15`, `src/ghosthand/capture/encoder.py:36-39`, `src/ghosthand/cli/main.py:43-45, 290-296` | **Fixed** |
| **L-02** | **Duplicated CDP WebSocket JSON-RPC Loop**: `CDPClient._send` and `CDPInspector._call` duplicated identical request-ID correlation and timeout loops. | `src/ghosthand/cdp/client.py:75-96`, `src/ghosthand/cdp/inspector.py:165-171` | **Fixed** |

---

## 4. Security Vulnerabilities and Mitigations

1. **Web Studio CSRF, DNS Rebinding, WebSocket Hijacking & Stored DOM XSS (`C-01`)**:
   - Added `_StudioSecurityMiddleware` (`src/ghosthand/dashboard/app.py:78-148`) enforcing loopback `Host` allowlisting (`127.0.0.1`, `localhost`, `::1`, `[::1]`), `Sec-Fetch-Site` cross-site rejection, strict `Origin == Host` matching on HTTP and `/ws/live` WebSocket upgrades (`app.py:310-332`), simple-request `Content-Type` (`text/plain`, `application/x-www-form-urlencoded`, `multipart/form-data`) blocking, custom `X-GhostHand-Request: 1` header enforcement on browser `POST`s, regex + resolved-parent confinement on `session_id` (`app.py:253-267`), and constant-time (`hmac.compare_digest`) `Authorization: Bearer` / `X-GhostHand-Token` authentication (`GHOSTHAND_DASHBOARD_TOKEN` / `--token`, mandatory for non-loopback `--host`).
   - Added `escHtml()` sanitization and DOM `createElement`/`textContent` rendering across `src/ghosthand/dashboard/studio.py:152-246`, plus `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, and `Referrer-Policy: no-referrer`.
2. **Immutable Operator Sandbox Baseline & Hardware Kill-Switch Latch (`C-02`)**:
   - `PolicyEngine` (`src/ghosthand/policy/rules.py:101-171`) snapshots `dry_run`, `allowed_processes`, `allowed_hwnds`, and `allowed_region` at startup. When invoked over MCP (`from_mcp=True`) with `allow_mcp_policy_override=False` (default), callers can **narrow** scopes to stricter subsets or turn `dry_run` **on**, never widen/clear operator scopes or disable operator `dry_run`.
   - `KillSwitch` (`src/ghosthand/policy/killswitch.py:18-63`) records `_hardware_tripped=True` on `WM_HOTKEY` (`Ctrl+Alt+Shift+K`) and top-left corner abort, blocking MCP `reset_killswitch()` unless `allow_mcp_killswitch_reset=True`, while still permitting human operator resets from GhostHand Studio.
3. **Command, URI, SMB/NTLM & App-Driver Boundary Enforcement (`C-03`, `H-03`, `H-05`)**:
   - Added `PolicyEngine.check_launch_target` (`policy/rules.py:172-236`) blocking UNC paths (`\\*`, `//*`), non-HTTP/settings URI schemes (`javascript:`, `file:`, `ms-msdt:`, etc.), malformed `ms-settings:` slugs, destructive system utilities, unallowlisted shells/LOLBins (`cmd`, `powershell`, `pwsh`, `mshta`, `wscript`, `cscript`, `rundll32`, `regsvr32`, `certutil`, `bitsadmin`, `wsl`, `bash`), and executables outside `allowed_processes`.
   - Hardened `BrowserDriver.navigate`, `ExplorerDriver.navigate_path`, `SettingsDriver.open_page`, and `find_visual_template` against UNC NTLM-leak paths, non-directory Explorer inputs, and oversized/unclosed template files.
   - Unified credential redaction via `is_sensitive_element` across `prune_uia_nodes`, `read_element_text_pattern`, `inspect_element`, and `zoom_region`.
4. **CDP Loopback & Target Confinement (`H-02`)**:
   - Added `validate_cdp_ws_url`, `validate_cdp_port`, `validate_cdp_target_id`, and `validate_cdp_navigation_url` (`src/ghosthand/cdp/client.py:20-73`), restricting WebSockets to `ws://{127.0.0.1,localhost,::1}:<allowed_port>/devtools/...`, confining `target_id` to `^[A-Za-z0-9._-]{1,128}$`, and restricting navigation to `http://`, `https://`, and `about:blank`.

---

## 5. Bugs Discovered and Fixed

- **`inspect_element(include_crop=True)` 2-tuple unpack crash** (`src/ghosthand/mcp/tools.py:1968-1976`): Fixed `img, _ = rt.capture.capture_rect(elem.bounds)` and passed `reference_bounds=elem.bounds` to `render_zoom_crop`.
- **Stuck modifier keys on `press_chord` / `press_key` exception** (`src/ghosthand/input/keyboard.py:133-167`) and unguarded clipboard restore (`keyboard.py:106-117`): Guaranteed reverse-order `key_up` and clipboard restoration inside `finally:` blocks.
- **JavaScript `\Z` regex bug & JSONC parse crash in `npx` CLI** (`packages/cli/src/harnesses.ts:116-163`): Replaced Python-only `\Z` with JS end-of-input `(?![\s\S])`, added `stripJsoncComments()`, escaped quotes/control characters in TOML `args`, and validated `serverName`.
- **64-bit `HDESK` truncation & unbounded clipboard `wstring_at`** (`src/ghosthand/win32/api.py`, `clipboard.py`, `dpi.py`): Added explicit 64-bit `argtypes`/`restype` for `GlobalSize`, `GetThreadDesktop`, `GetUserObjectInformationW`, and `PostQuitMessage`; bounded `wstring_at(ptr, max_wchars)` by `GlobalSize(handle)`.
- **`DebugHUD` message-loop termination** (`src/ghosthand/overlay/hud.py:87-89`): Replaced `PostMessageW(None, WM_QUIT, 0, 0)` with `PostQuitMessage(0)` on `WM_DESTROY` and guarded GDI pens in `try ... finally:`.
- **Blind foreground typing when target app is closed** (`src/ghosthand/apps/base.py:46-59`): Raised `GhostHandError(code="window_not_found")` when `dry_run=False` and no matching window exists.
- **Undeclared `starlette` / `uvicorn` dependencies** (`pyproject.toml:45-48`): Added explicit versioned dependencies.

---

## 6. Performance Improvements

1. **C-Accelerated Visual Template Matching — 4.67x Faster** (`src/ghosthand/vision/matcher.py:21-125`):
   - Replaced nested pure-Python byte-by-byte SAD loops with Pillow's C-level `ImageChops.difference(...).histogram()` and fixed coarse-pass stride collapse (`stride // 2 == 1` at `step=2`).
   - **Measured Result (`eval_04_template_match`)**: Dropped from **375.0 ms -> 80.29 ms** (exact match at `(140, 80)`, `score=1.0`), cutting full 20-case eval runtime from **~675 ms -> 387.0 ms**.
2. **Threshold-Bounded Block-Grid Frame Diffing** (`src/ghosthand/capture/diff.py:55-76`):
   - Added zero-allocation short-circuit when `changed_pixels == 0` (0 tile crops vs 2,040 crops on 1080p) and C-level `diff_img.point(lut).getbbox()` ROI bounding so only blocks inside the changed bounding box are scanned (**30.98 ms** median 1080p diff + dHash).
3. **Thread-Local `IVirtualDesktopManager` COM Caching** (`src/ghosthand/win32/virtual_desktop.py:45-95`):
   - Cached COM interface pointers in `threading.local()`, eliminating 60–100 `CoCreateInstance` calls per `enumerate_windows()` (**0.06 ms** median window enumeration).
4. **Persistent WinRT `OcrEngine` Language Cache** (`src/ghosthand/ocr/winrt_ocr.py:40-75`):
   - Cached `OcrEngine` instances per language tag in `$engineCache` inside the warm PowerShell worker (**23.16 ms** median warm offline OCR).

---

## 7. Refactoring Performed

- **Shared Desktop Name Helper**: Extracted `get_current_desktop_name()` into `src/ghosthand/win32/dpi.py:61-77` and removed duplicated untyped ctypes helpers from `src/ghosthand/cli/doctor.py` and `tests/integration/test_win32_capture.py`.
- **Shared CDP Security & JSON-RPC Transport**: Consolidated `send_cdp_command` and URL/port/target validators in `src/ghosthand/cdp/client.py:20-96`, reused by both `CDPClient` and `CDPInspector`.
- **Unified Process Launch Policy**: Centralized all executable, interpreter, UNC, and URI launch rules into `PolicyEngine.check_launch_target` (`src/ghosthand/policy/rules.py:172-236`), invoked consistently by `win32/launcher.py`, `mcp/tools.py`, and `apps/settings.py`.
- **Deterministic WinRT Worker Shutdown**: Consolidated subprocess teardown and pipe cleanup into `WinRTOCREngine._shutdown_proc` (`src/ghosthand/ocr/winrt_ocr.py:232-265`).

---

## 8. Tests Executed and Actual Observed Results

All tests, evaluations, schema checks, and package builds were executed and verified:

1. **Full Pytest Suite (Unit + Live Windows Integration + Security Regressions)**:
   - Command: `uv run pytest -v`
   - Result: **56 passed, 0 failed in 8.68s** (including 9 new multi-assertion security & bug regression tests in `tests/unit/test_security_and_audit_regressions.py` + live MCP `stdio` roundtrip + live COM STA `IUIAutomation` + live WinRT OCR + live Win32 monitors/events).
2. **20-Case Windows Computer-Use Evaluation Suite**:
   - Command: `uv run ghosthand eval --markdown`
   - Result: **20/20 passed (100.0%) in 387.0 ms**.
3. **Subsystem Latency Benchmark Suite**:
   - Command: `uv run ghosthand benchmark --iterations 3 --markdown`
   - Result: `win32.enumerate_monitors` **0.05 ms**, `win32.enumerate_windows` **0.06 ms**, `uia.walk_and_prune` **2.70 ms**, `capture.som_render_50` **11.07 ms**, `capture.diff_frames_1080p` **30.98 ms**, `ocr.winrt_warm` **23.16 ms**, `capture.encode_webp_1600` **241.67 ms**.
4. **MCP Protocol Schema, Resource & Prompt Validation**:
   - Verified via `MCPServer.list_tools()`, `list_resources()`, `list_prompts()`: **`compact=11` valid JSON-Schema object tools, `full=44` valid JSON-Schema object tools, `4` resources, `2` prompts**, Python `compileall` exit code `0`.
5. **Python Wheel/Sdist & TypeScript CLI Build + Node Functional Test**:
   - `uv build`: Built `ghosthand_computer_use-0.1.0-py3-none-any.whl` (153,420 B) and `ghosthand_computer_use-0.1.0.tar.gz` (202,896 B) cleanly (`exit 0`).
   - `packages/cli`: `npm run check` (`tsc --noEmit`) -> `exit 0`; `npm run build` (`tsc`) -> `exit 0`; Node functional test of `dist/harnesses.js` (idempotent TOML EOF upsert, quote escaping, JSONC comment stripping, header-injection rejection) -> `TS_CLI_VERIFIED_OK`.
6. **Environment Note (Explicitly Documented Testing Boundary)**:
   - Commands in this automated environment run inside an isolated non-interactive desktop station (`exebox-*`), where full-desktop GDI `BitBlt` returns `Access is denied` by Windows kernel design (`ghosthand doctor` reports `CaptureEngine: WARN`). Pixel pipelines, encoders, redaction, SoM rendering, template matching, zoom-crop, and `inspect_element(include_crop=True)` are verified on synthetic and mocked frames; live `mss`/`PrintWindow` desktop capture operates on standard interactive `Default` Windows desktops.

---

## 9. Remaining Technical Debt — Resolved

1. **Zero-Temp-File In-Memory WinRT OCR & Optional In-Process Projection**: Upgraded `src/ghosthand/ocr/winrt_ocr.py` to support optional in-process `winrt` bindings (`ghosthand-computer-use[ocr]`), eliminated `%TEMP%` PNG disk I/O via `InMemoryRandomAccessStream` in the PowerShell fallback (`powershell_winrt_memstream`), and added `prewarm_ocr` / `warm_async()`.
2. **Hybrid CDP/UIA-First App Drivers with Focus Verification**: Upgraded `apps/browser.py` (CDP-first `navigate`/`new_tab`/`close_tab`/`reload`), `apps/explorer.py` (UIA `ValuePattern` address-bar resolution before `Alt+D`), and `apps/base.py`/`vscode.py`/`terminal.py` (`verify_window_still_focused` re-validation before typing).
3. **Non-Blocking Async Thread Offloading**: Verified `mcp 2.3.0` offloads sync MCP tool functions via `anyio.to_thread.run_sync`, and offloaded blocking Win32/UIA/Workflow/IO calls in `src/ghosthand/dashboard/app.py` via `asyncio.to_thread(...)` so `/ws/live` heartbeats never stall.

---

## 10. Future Development Roadmap — Implemented

1. **Optional `Windows.Graphics.Capture` (WGC / Direct3D11) Backend**: Implemented `src/ghosthand/capture/wgc.py` (`probe_wgc_capability`, `WGCCaptureBackend`) wired into `CaptureEngine(backend="auto" | "wgc" | "mss" | "print_window")` and `[project.optional-dependencies] wgc` in `pyproject.toml`, surfaced in `ghosthand doctor`.
2. **In-Process `winrt` OCR Optional Extra**: Added `[project.optional-dependencies] ocr` in `pyproject.toml` and `_InProcessWinRTOCR` in `src/ghosthand/ocr/winrt_ocr.py` with automatic fallback.
3. **Signed Tamper-Evident Hash-Chained Audit Receipts & Named Policy Presets**: Added SHA-256 hash chaining + optional HMAC-SHA256 signing in `src/ghosthand/session/recorder.py`, `verify_session_chain` + HTML verification badges in `src/ghosthand/session/replay.py`, CLI `ghosthand verify-session`, and 5 named presets (`observer-only`, `browser-only`, `ide-only`, `office-safe`, `unrestricted-local`) in `src/ghosthand/policy/presets.py` (`--policy-preset`, `ghosthand presets`).
4. **CI Static Analysis Gate (`Ruff` + `Mypy` + `tsc --noEmit`)**: Configured `[tool.ruff]` and `[tool.mypy]` in `pyproject.toml`, wired both plus `npm run check` into `.github/workflows/ci.yml`, and verified `ruff check src tests` (0 errors), `mypy src` (0 issues across 85 files), and `pytest -v` (61/61 passed).
