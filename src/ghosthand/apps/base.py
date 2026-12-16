"""Base driver abstractions and registry for Windows Native App Packs."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from ghosthand.errors import GhostHandError
from ghosthand.types import ActionResult
from ghosthand.win32.windows import find_windows, focus_window, get_foreground_window_info


class AppDriver(ABC):
    """High-reliability driver for a specific Windows application family."""

    app_id: str = ""
    process_hints: tuple[str, ...] = ()
    supported_actions: tuple[str, ...] = ()

    @abstractmethod
    def execute(self, action: str, params: dict[str, Any], runtime: Any) -> ActionResult:
        """Execute a named app-specific action under Policy, KillSwitch, and InputLock."""

    def ensure_target_focused(
        self,
        runtime: Any,
        *,
        hwnd: int | None = None,
        process_names: tuple[str, ...] | None = None,
    ) -> int | None:
        if hwnd is not None:
            wins = find_windows(hwnd=hwnd)
            if not wins:
                raise GhostHandError(f"Window {hwnd} not found", code="window_not_found")
            runtime.policy.check_window(wins[0], action=f"app.{self.app_id}")
            if not runtime.config.policy.dry_run:
                focus_window(wins[0].hwnd)
            return wins[0].hwnd

        fg = get_foreground_window_info()
        hints = process_names or self.process_hints
        if fg is not None and any(h in fg.process_name.lower() for h in hints):
            runtime.policy.check_window(fg, action=f"app.{self.app_id}")
            return fg.hwnd

        for proc in hints:
            matches = find_windows(process_name=proc)
            if matches:
                runtime.policy.check_window(matches[0], action=f"app.{self.app_id}")
                if not runtime.config.policy.dry_run:
                    focus_window(matches[0].hwnd)
                return matches[0].hwnd
        if not runtime.config.policy.dry_run:
            raise GhostHandError(
                f"No open window found for app driver '{self.app_id}' ({', '.join(hints)})",
                code="window_not_found",
                hint="Launch the target application first with launch_app before invoking app_action.",
            )
        return None

    def verify_window_still_focused(self, runtime: Any, expected_hwnd: int | None) -> None:
        """Re-check foreground policy before sending text after a shortcut chord."""
        if runtime.config.policy.dry_run:
            return
        fg = get_foreground_window_info()
        if fg is not None:
            runtime.policy.check_window(fg, action=f"app.{self.app_id}")
        if expected_hwnd and fg is not None and fg.hwnd != expected_hwnd:
            # Allow child dialog belonging to same process (e.g. VS Code quick-open)
            wins = find_windows(hwnd=expected_hwnd)
            if wins and wins[0].pid != fg.pid:
                raise GhostHandError(
                    f"Foreground focus shifted away from '{self.app_id}' (expected hwnd={expected_hwnd}, got '{fg.process_name}')",
                    code="focus_lost",
                    hint="Re-focus the target application window and retry.",
                )


class AppDriverRegistry:
    """Registry mapping app_id -> AppDriver instance."""

    def __init__(self) -> None:
        self._drivers: dict[str, AppDriver] = {}

    def register(self, driver: AppDriver) -> None:
        self._drivers[driver.app_id] = driver

    def get(self, app_id: str) -> AppDriver:
        key = app_id.lower().strip()
        if key not in self._drivers:
            raise GhostHandError(
                f"Unknown app driver '{app_id}'",
                code="unknown_app_driver",
                hint=f"Available drivers: {', '.join(sorted(self._drivers.keys()))}",
            )
        return self._drivers[key]

    def list_drivers(self) -> list[dict[str, Any]]:
        return [
            {
                "app_id": d.app_id,
                "process_hints": list(d.process_hints),
                "supported_actions": list(d.supported_actions),
            }
            for d in self._drivers.values()
        ]
