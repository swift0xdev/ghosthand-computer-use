"""Human Takeover Guardian: detects physical human mouse/keyboard takeover and yields control."""

from __future__ import annotations

import ctypes
import math
import threading
import time

from ghosthand.errors import GhostHandError
from ghosthand.types import Point
from ghosthand.win32 import api


class HumanTakeoverError(GhostHandError):
    code = "human_takeover"


class HumanTakeoverGuardian:
    """Monitors physical user input between agent actions and pauses automation if human takes over."""

    def __init__(
        self,
        *,
        enabled: bool = False,
        cursor_drift_px: int = 60,
        grace_window_ms: int = 350,
    ) -> None:
        self._enabled = enabled
        self._cursor_drift_px = max(15, cursor_drift_px)
        self._grace_window_ms = max(50, grace_window_ms)
        self._lock = threading.Lock()
        self._last_agent_pos: Point | None = None
        self._last_agent_tick_ms: int = 0
        self._last_agent_wall_ms: int = 0
        self._paused: bool = False
        self._pause_reason: str = ""

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def is_paused(self) -> bool:
        with self._lock:
            return self._paused

    @property
    def pause_reason(self) -> str:
        with self._lock:
            return self._pause_reason

    def configure(
        self,
        *,
        enabled: bool | None = None,
        cursor_drift_px: int | None = None,
    ) -> None:
        with self._lock:
            if enabled is not None:
                self._enabled = enabled
            if cursor_drift_px is not None:
                self._cursor_drift_px = max(15, cursor_drift_px)

    def resume(self) -> None:
        with self._lock:
            self._paused = False
            self._pause_reason = ""
            self._last_agent_pos = self._read_cursor_pos()
            self._last_agent_tick_ms = self._read_last_input_tick()
            self._last_agent_wall_ms = int(time.time() * 1000)

    def mark_agent_action(self, target_pos: Point | None = None) -> None:
        """Record the cursor position and tick right after GhostHand injects input."""
        with self._lock:
            self._last_agent_pos = target_pos or self._read_cursor_pos()
            self._last_agent_tick_ms = self._read_last_input_tick()
            self._last_agent_wall_ms = int(time.time() * 1000)

    def check_takeover(
        self,
        *,
        observed_pos: Point | None = None,
        observed_input_tick: int | None = None,
        now_wall_ms: int | None = None,
    ) -> None:
        """Raise HumanTakeoverError if human moved the mouse or typed outside GhostHand's window."""
        with self._lock:
            if not self._enabled:
                return
            if self._paused:
                raise HumanTakeoverError(
                    f"Automation yielded to human: {self._pause_reason}",
                    hint="Call reset_killswitch / resume_guardian once the human finishes using the desktop.",
                )
            if self._last_agent_wall_ms == 0:
                return

            now_ms = now_wall_ms if now_wall_ms is not None else int(time.time() * 1000)
            if (now_ms - self._last_agent_wall_ms) < self._grace_window_ms:
                return

            cur_pos = observed_pos if observed_pos is not None else self._read_cursor_pos()
            cur_tick = (
                observed_input_tick
                if observed_input_tick is not None
                else self._read_last_input_tick()
            )

            if self._last_agent_pos is not None and cur_pos is not None:
                drift = math.hypot(
                    cur_pos.x - self._last_agent_pos.x,
                    cur_pos.y - self._last_agent_pos.y,
                )
                if drift >= self._cursor_drift_px:
                    self._paused = True
                    self._pause_reason = (
                        f"Physical mouse moved {int(drift)}px away from last agent target"
                    )
                    raise HumanTakeoverError(
                        f"Automation yielded to human: {self._pause_reason}",
                        hint="Human took control of the cursor; wait or resume explicitly.",
                    )

            if self._last_agent_tick_ms and cur_tick > self._last_agent_tick_ms + self._grace_window_ms:
                self._paused = True
                self._pause_reason = "Physical keyboard/mouse input detected outside agent window"
                raise HumanTakeoverError(
                    f"Automation yielded to human: {self._pause_reason}",
                    hint="Human typed or clicked manually; wait or resume explicitly.",
                )

    def _read_cursor_pos(self) -> Point | None:
        pt = api.POINT()
        if api.user32.GetCursorPos(ctypes.byref(pt)):
            return Point(x=int(pt.x), y=int(pt.y))
        return None

    def _read_last_input_tick(self) -> int:
        lii = api.LASTINPUTINFO()
        lii.cbSize = ctypes.sizeof(api.LASTINPUTINFO)
        if api.user32.GetLastInputInfo(ctypes.byref(lii)):
            return int(lii.dwTime)
        return 0
