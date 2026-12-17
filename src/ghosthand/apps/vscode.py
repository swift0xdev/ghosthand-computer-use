"""VS Code / Cursor / Windsurf native Windows driver."""

from __future__ import annotations

import time
from typing import Any

from ghosthand.apps.base import AppDriver
from ghosthand.errors import GhostHandError
from ghosthand.types import ActionResult


class VSCodeDriver(AppDriver):
    app_id = "vscode"
    process_hints = ("code.exe", "cursor.exe", "windsurf.exe")
    supported_actions = (
        "command_palette",
        "run_command",
        "quick_open",
        "toggle_terminal",
        "save_all",
        "find_in_files",
    )

    def execute(self, action: str, params: dict[str, Any], runtime: Any) -> ActionResult:
        t0 = time.perf_counter()
        base_ev_ts = int(time.time() * 1000)
        hwnd = self.ensure_target_focused(runtime, hwnd=params.get("hwnd"))
        dry = runtime.config.policy.dry_run

        def _events() -> int:
            return len(runtime.events.events_since(base_ev_ts)) if getattr(runtime, "events", None) and runtime.events.is_running else 0

        if action == "command_palette":
            if not dry:
                if hasattr(runtime, "choreograph_shortcut"):
                    runtime.choreograph_shortcut("ctrl+shift+p")
                with runtime.input_lock.acquire("app.vscode.command_palette"):
                    runtime.keyboard.press_chord("ctrl+shift+p")
            return ActionResult(
                ok=True,
                action="app.vscode.command_palette",
                method="dry_run" if dry else "app_driver.vscode",
                verified_change=not dry,
                events_observed=_events(),
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                message=f"Opened command palette (hwnd={hwnd})",
            )

        if action == "run_command":
            cmd = str(params.get("command") or "").strip()
            if not cmd:
                raise GhostHandError("run_command requires params['command']", code="invalid_params")
            if not dry:
                if hasattr(runtime, "choreograph_shortcut"):
                    runtime.choreograph_shortcut("ctrl+shift+p")
                with runtime.input_lock.acquire("app.vscode.run_command"):
                    runtime.keyboard.press_chord("ctrl+shift+p")
                    time.sleep(0.14)
                    self.verify_window_still_focused(runtime, hwnd)
                    runtime.keyboard.type_text(cmd, press_enter=False)
                    time.sleep(0.06)
                    runtime.keyboard.press_key("enter")
            return ActionResult(
                ok=True,
                action="app.vscode.run_command",
                method="dry_run" if dry else "app_driver.vscode",
                verified_change=not dry,
                events_observed=_events(),
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                message=f"Executed VS Code command '{cmd}'",
            )

        if action == "quick_open":
            path_query = str(params.get("file") or "")
            if not dry:
                if hasattr(runtime, "choreograph_shortcut"):
                    runtime.choreograph_shortcut("ctrl+p")
                with runtime.input_lock.acquire("app.vscode.quick_open"):
                    runtime.keyboard.press_chord("ctrl+p")
                    if path_query:
                        time.sleep(0.12)
                        self.verify_window_still_focused(runtime, hwnd)
                        runtime.keyboard.type_text(path_query, press_enter=False)
                        if bool(params.get("open", True)):
                            time.sleep(0.06)
                            runtime.keyboard.press_key("enter")
            return ActionResult(
                ok=True,
                action="app.vscode.quick_open",
                method="dry_run" if dry else "app_driver.vscode",
                verified_change=not dry,
                events_observed=_events(),
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                message=f"Quick open '{path_query}'",
            )

        chord_map = {
            "toggle_terminal": "ctrl+`",
            "save_all": "ctrl+k",
            "find_in_files": "ctrl+shift+f",
        }
        if action in chord_map:
            chord = chord_map[action]
            if not dry:
                if hasattr(runtime, "choreograph_shortcut"):
                    runtime.choreograph_shortcut(chord)
                with runtime.input_lock.acquire(f"app.vscode.{action}"):
                    runtime.keyboard.press_chord(chord)
                    if action == "save_all":
                        time.sleep(0.05)
                        runtime.keyboard.press_key("s")
            return ActionResult(
                ok=True,
                action=f"app.vscode.{action}",
                method="dry_run" if dry else "app_driver.vscode",
                verified_change=not dry,
                events_observed=_events(),
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                message=f"Triggered {action}",
            )

        raise GhostHandError(f"Unsupported vscode action: {action}", code="unsupported_action")
