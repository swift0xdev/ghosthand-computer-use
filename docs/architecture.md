# GhostHand Architecture

GhostHand is structured into modular, testable Windows-native subsystems:

1. **`win32/`**: Per-Monitor V2 DPI transforms (`0..1000` normalized, physical, logical), DWM-accurate `EnumWindows` with `DWMWA_CLOAKED` filtering, `SetWinEventHook` background monitor, clipboard, and `IVirtualDesktopManager`.
2. **`capture/` & `vision/`**: `mss` + `PrintWindow` + `BitBlt` fallback, block-grid dirty-rect frame diffing + dHash, Set-of-Mark (SoM) collision-avoidant overlay renderer, WebP/JPEG encoder, `3x` Zoom-Crop sub-grid precision vision, and pure-Pillow multi-scale template matching.
3. **`uia/`**: Dedicated STA COM worker thread hosting `CUIAutomation` and `IUIAutomationCacheRequest`, semantic tree pruner, direct UIA pattern execution, fuzzy/spatial search, and app-family adapters (`chromium`, `electron`, `winui3`, `wpf`, `explorer`, `win32`).
4. **`ocr/`**: Persistent warmed `Windows.Media.Ocr` worker returning word/line bounding boxes offline across installed language packs.
5. **`cdp/`**: Local Chromium/Electron DevTools discovery, AXTree extraction, Shadow-DOM piercing (`>>>`), tab manager, file input injection, and console/network diagnostics.
6. **`input/` & `background/`**: Hardware scancode + `KEYEVENTF_UNICODE` `SendInput` controllers, post-action verification loop, and non-intrusive `PostMessageW` background window controller.
7. **`state/`, `policy/`, `workflows/`, `apps/`**: Monotonic `stateId` snapshot store, structural UIA diffing, sensitive-app blocklist, atomic `InputLock`, global `Ctrl+Alt+Shift+K` kill-switch, declarative `WorkflowEngine`, and 5 native App Drivers (`vscode`, `browser`, `terminal`, `explorer`, `settings`).
8. **`overlay/`, `session/`, `dashboard/`, `mcp/`, `cli/`, `evals/`**: Win32 layered HUD, JSONL audit + HTML replay, Starlette Web Studio (`REST + WebSocket`), 37-tool MCP server (`stdio` + `streamable-http`), 9-harness auto-installer, and deterministic 10-case eval suite.
