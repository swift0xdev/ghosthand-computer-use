"""Windows File Explorer native driver."""

from __future__ import annotations

from pathlib import Path
import re
import time
from typing import Any

from ghosthand.apps.base import AppDriver
from ghosthand.errors import GhostHandError, PolicyBlockedError
from ghosthand.types import ActionResult, Rect
from ghosthand.uia.patterns import execute_element_pattern
from ghosthand.uia.pruner import prune_uia_nodes
from ghosthand.uia.walker import walk_uia_tree

_LOCAL_DRIVE_PATH_RE = re.compile(r"^[A-Za-z]:[\\/]")


class ExplorerDriver(AppDriver):
    app_id = "explorer"
    process_hints = ("explorer.exe",)
    supported_actions = (
        "navigate_path",
        "search",
        "new_folder",
        "up_directory",
        "refresh",
        "select_all",
    )

    def _try_uia_navigate_path(self, hwnd: int | None, target_path: str) -> bool:
        if not hwnd:
            return False
        try:
            raw = walk_uia_tree(hwnd=hwnd, max_depth=12, max_nodes=400, walk_timeout_ms=600)
            ref = raw[0].bounds if raw and not raw[0].bounds.is_empty() else Rect(left=0, top=0, right=1920, bottom=1080)
            elems = prune_uia_nodes(raw, reference_bounds=ref)
            addr = next(
                (
                    el
                    for el in elems
                    if el.control_type == "Edit"
                    and (el.automation_id == "1001" or "address" in el.name.lower())
                    and "Value" in el.patterns
                ),
                None,
            )
            if addr is None:
                return False
            ok, _ = execute_element_pattern(addr, "set_value", value=target_path)
            if ok:
                execute_element_pattern(addr, "focus")
                return True
        except Exception:
            return False
        return False

    def execute(self, action: str, params: dict[str, Any], runtime: Any) -> ActionResult:
        t0 = time.perf_counter()
        base_ev_ts = int(time.time() * 1000)
        hwnd = self.ensure_target_focused(runtime, hwnd=params.get("hwnd"))
        dry = runtime.config.policy.dry_run

        def _events() -> int:
            return len(runtime.events.events_since(base_ev_ts)) if getattr(runtime, "events", None) and runtime.events.is_running else 0

        if action == "navigate_path":
            path_str = str(params.get("path") or "").strip()
            if not path_str:
                raise GhostHandError("navigate_path requires params['path']", code="invalid_params")
            if path_str.startswith(("\\\\", "//")) or any(ord(c) < 32 for c in path_str):
                raise PolicyBlockedError(
                    f"Blocked unsafe Explorer path '{path_str}'",
                    hint="UNC network paths and control characters are prohibited in Explorer address bar.",
                )
            resolved = Path(path_str).expanduser()
            if not _LOCAL_DRIVE_PATH_RE.match(str(resolved)):
                raise PolicyBlockedError(
                    f"Explorer navigate_path requires an explicit local directory path, got '{path_str}'",
                    hint="Pass an absolute Windows path such as 'C:\\Users\\...'.",
                )
            if resolved.exists() and not resolved.is_dir():
                raise PolicyBlockedError(
                    f"Explorer navigate_path target '{path_str}' is a file, not a directory",
                    hint="Pass a directory path to avoid launching files from Explorer's address bar.",
                )
            if not dry and not resolved.is_dir():
                raise GhostHandError(
                    f"Directory does not exist: '{resolved}'",
                    code="invalid_params",
                )
            method = "dry_run" if dry else "app_driver.explorer"
            if not dry:
                with runtime.input_lock.acquire("app.explorer.navigate_path"):
                    if self._try_uia_navigate_path(hwnd, str(resolved)):
                        runtime.keyboard.press_key("enter")
                        method = "app_driver.explorer.uia"
                    else:
                        runtime.keyboard.press_chord("alt+d")
                        time.sleep(0.09)
                        runtime.keyboard.press_chord("ctrl+a")
                        time.sleep(0.025)
                        runtime.keyboard.press_key("backspace")
                        time.sleep(0.025)
                        self.verify_window_still_focused(runtime, hwnd)
                        runtime.keyboard.type_text(str(resolved), press_enter=False)
                        time.sleep(0.04)
                        runtime.keyboard.press_key("enter")
            return ActionResult(
                ok=True,
                action="app.explorer.navigate_path",
                method=method,
                verified_change=not dry,
                events_observed=_events(),
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                message=f"Navigated Explorer to '{path_str}'",
            )

        if action == "search":
            query = str(params.get("query") or "")
            if not dry:
                with runtime.input_lock.acquire("app.explorer.search"):
                    runtime.keyboard.press_chord("ctrl+e")
                    if query:
                        time.sleep(0.09)
                        self.verify_window_still_focused(runtime, hwnd)
                        runtime.keyboard.press_chord("ctrl+a")
                        time.sleep(0.02)
                        runtime.keyboard.press_key("backspace")
                        runtime.keyboard.type_text(query, press_enter=True)
            return ActionResult(
                ok=True,
                action="app.explorer.search",
                method="dry_run" if dry else "app_driver.explorer",
                verified_change=not dry,
                events_observed=_events(),
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                message=f"Explorer search '{query}'",
            )

        chords = {
            "new_folder": "ctrl+shift+n",
            "up_directory": "alt+up",
            "refresh": "f5",
            "select_all": "ctrl+a",
        }
        if action in chords:
            if not dry:
                with runtime.input_lock.acquire(f"app.explorer.{action}"):
                    key_or_chord = chords[action]
                    if "+" in key_or_chord:
                        runtime.keyboard.press_chord(key_or_chord)
                    else:
                        runtime.keyboard.press_key(key_or_chord)
            return ActionResult(
                ok=True,
                action=f"app.explorer.{action}",
                method="dry_run" if dry else "app_driver.explorer",
                verified_change=not dry,
                events_observed=_events(),
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                message=f"Explorer action '{action}' completed",
            )

        raise GhostHandError(f"Unsupported explorer action: {action}", code="unsupported_action")
