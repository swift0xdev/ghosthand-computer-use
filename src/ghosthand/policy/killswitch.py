"""Global Win32 hardware kill-switch hotkey (Ctrl+Alt+Shift+K) and optional corner abort."""

from __future__ import annotations

import ctypes
import threading
import time

from ghosthand.errors import KillSwitchActiveError, PolicyBlockedError
from ghosthand.win32 import api

HOTKEY_ID = 0x4748  # 'GH'


class KillSwitch:
    """Global emergency abort latch triggered by Ctrl+Alt+Shift+K or top-left corner watchdog."""

    def __init__(self, *, enable_corner_abort: bool = False) -> None:
        self._tripped = threading.Event()
        self._reason: str = ""
        self._hardware_tripped: bool = False
        self._enable_corner_abort = enable_corner_abort
        self._thread: threading.Thread | None = None
        self._thread_id: int = 0
        self._stop = threading.Event()
        self._hotkey_registered = False

    @property
    def is_tripped(self) -> bool:
        return self._tripped.is_set()

    @property
    def is_hardware_tripped(self) -> bool:
        return self._hardware_tripped

    @property
    def reason(self) -> str:
        return self._reason

    @property
    def hotkey_registered(self) -> bool:
        return self._hotkey_registered

    def trip(self, reason: str = "Emergency kill-switch triggered", *, hardware: bool = False) -> None:
        self._reason = reason
        if hardware:
            self._hardware_tripped = True
        self._tripped.set()

    def reset(self, *, from_mcp: bool = False, allow_hardware_reset: bool = False) -> None:
        if from_mcp and self._hardware_tripped and not allow_hardware_reset:
            raise PolicyBlockedError(
                "MCP caller cannot reset a hardware-tripped emergency kill-switch",
                hint="Reset the kill-switch manually in GhostHand Studio or enable allow_mcp_killswitch_reset.",
            )
        self._hardware_tripped = False
        self._reason = ""
        self._tripped.clear()

    def assert_clear(self) -> None:
        if self._enable_corner_abort:
            pt = api.POINT()
            if api.user32.GetCursorPos(ctypes.byref(pt)):
                if pt.x <= 2 and pt.y <= 2:
                    self.trip(
                        "Cursor moved into top-left emergency abort corner (0..2, 0..2)",
                        hardware=True,
                    )
        if self._tripped.is_set():
            raise KillSwitchActiveError(
                f"Execution halted: {self._reason or 'kill-switch active'}",
                hint="Reset via GhostHand Studio (or reset_killswitch if permitted) once the desktop is safe.",
            )

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run_loop, name="ghosthand-killswitch", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread_id:
            api.user32.PostThreadMessageW(self._thread_id, api.WM_QUIT, 0, 0)
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.0)
        self._thread = None
        self._thread_id = 0

    def _run_loop(self) -> None:
        self._thread_id = int(api.kernel32.GetCurrentThreadId())
        mods = api.MOD_CONTROL | api.MOD_ALT | api.MOD_SHIFT | api.MOD_NOREPEAT
        # VK_K = 0x4B
        self._hotkey_registered = bool(api.user32.RegisterHotKey(None, HOTKEY_ID, mods, 0x4B))
        msg = api.MSG()
        try:
            while not self._stop.is_set():
                if self._hotkey_registered:
                    while api.user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, api.PM_REMOVE):
                        if msg.message == api.WM_QUIT:
                            return
                        if msg.message == api.WM_HOTKEY and msg.wParam == HOTKEY_ID:
                            self.trip("Global hotkey Ctrl+Alt+Shift+K pressed", hardware=True)
                time.sleep(0.05)
        finally:
            if self._hotkey_registered:
                api.user32.UnregisterHotKey(None, HOTKEY_ID)
                self._hotkey_registered = False
