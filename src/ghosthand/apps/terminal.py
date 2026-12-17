"""Windows Terminal / PowerShell / cmd native driver."""

from __future__ import annotations

import time
from typing import Any

from ghosthand.apps.base import AppDriver
from ghosthand.errors import GhostHandError
from ghosthand.types import ActionResult


class TerminalDriver(AppDriver):
    app_id = "terminal"
    process_hints = ("windowsterminal.exe", "pwsh.exe", "powershell.exe", "cmd.exe", "conhost.exe")
    supported_actions = ("run_command", "new_tab", "clear", "interrupt", "split_pane")

    def execute(self, action: str, params: dict[str, Any], runtime: Any) -> ActionResult:
        t0 = time.perf_counter()
        base_ev_ts = int(time.time() * 1000)
        hwnd = self.ensure_target_focused(runtime, hwnd=params.get("hwnd"))
        dry = runtime.config.policy.dry_run

        def _events() -> int:
            return len(runtime.events.events_since(base_ev_ts)) if getattr(runtime, "events", None) and runtime.events.is_running else 0

        if action == "run_command":
            cmd = str(params.get("command") or "")
            if not cmd:
                raise GhostHandError("run_command requires params['command']", code="invalid_params")
            if not dry:
                with runtime.input_lock.acquire("app.terminal.run_command"):
                    self.verify_window_still_focused(runtime, hwnd)
                    runtime.keyboard.type_text(cmd, press_enter=True)
            return ActionResult(
                ok=True,
                action="app.terminal.run_command",
                method="dry_run" if dry else "app_driver.terminal",
                verified_change=not dry,
                events_observed=_events(),
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                message=f"Sent terminal command ({len(cmd)} chars, hwnd={hwnd})",
            )

        if action == "clear":
            if not dry:
                with runtime.input_lock.acquire("app.terminal.clear"):
                    runtime.keyboard.type_text("cls", press_enter=True)
            return ActionResult(
                ok=True,
                action="app.terminal.clear",
                method="dry_run" if dry else "app_driver.terminal",
                verified_change=not dry,
                events_observed=_events(),
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                message="Cleared terminal",
            )

        chords = {
            "new_tab": "ctrl+shift+t",
            "interrupt": "ctrl+c",
            "split_pane": "alt+shift+d",
        }
        if action in chords:
            if not dry:
                with runtime.input_lock.acquire(f"app.terminal.{action}"):
                    runtime.keyboard.press_chord(chords[action])
            return ActionResult(
                ok=True,
                action=f"app.terminal.{action}",
                method="dry_run" if dry else "app_driver.terminal",
                verified_change=not dry,
                events_observed=_events(),
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                message=f"Terminal action '{action}' completed",
            )

        raise GhostHandError(f"Unsupported terminal action: {action}", code="unsupported_action")
