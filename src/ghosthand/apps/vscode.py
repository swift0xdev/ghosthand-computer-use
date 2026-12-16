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
        hwnd = self.ensure_target_focused(runtime, hwnd=params.get("hwnd"))
        dry = runtime.config.policy.dry_run

        if action == "command_palette":
            if not dry:
                with runtime.input_lock.acquire("app.vscode.command_palette"):
                    runtime.keyboard.press_chord("ctrl+shift+p")
            return ActionResult(
                ok=True,
                action="app.vscode.command_palette",
                method="dry_run" if dry else "app_driver.vscode",
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                message=f"Opened command palette (hwnd={hwnd})",
            )

        if action == "run_command":
            cmd = str(params.get("command") or "").strip()
            if not cmd:
                raise GhostHandError("run_command requires params['command']", code="invalid_params")
            if not dry:
                with runtime.input_lock.acquire("app.vscode.run_command"):
                    runtime.keyboard.press_chord("ctrl+shift+p")
                    time.sleep(0.12)
                    self.verify_window_still_focused(runtime, hwnd)
                    runtime.keyboard.type_text(cmd, press_enter=True)
            return ActionResult(
                ok=True,
                action="app.vscode.run_command",
                method="dry_run" if dry else "app_driver.vscode",
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                message=f"Executed VS Code command '{cmd}'",
            )

        if action == "quick_open":
            path_query = str(params.get("file") or "")
            if not dry:
                with runtime.input_lock.acquire("app.vscode.quick_open"):
                    runtime.keyboard.press_chord("ctrl+p")
                    if path_query:
                        time.sleep(0.1)
                        self.verify_window_still_focused(runtime, hwnd)
                        runtime.keyboard.type_text(path_query, press_enter=bool(params.get("open", True)))
            return ActionResult(
                ok=True,
                action="app.vscode.quick_open",
                method="dry_run" if dry else "app_driver.vscode",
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
                with runtime.input_lock.acquire(f"app.vscode.{action}"):
                    runtime.keyboard.press_chord(chord)
                    if action == "save_all":
                        time.sleep(0.05)
                        runtime.keyboard.press_key("s")
            return ActionResult(
                ok=True,
                action=f"app.vscode.{action}",
                method="dry_run" if dry else "app_driver.vscode",
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                message=f"Triggered {action}",
            )

        raise GhostHandError(f"Unsupported vscode action: {action}", code="unsupported_action")
