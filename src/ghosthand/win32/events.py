"""Background SetWinEventHook monitor for foreground, focus, and UI mutation events."""

from __future__ import annotations

import ctypes
import os
import threading
import time
from collections import deque
from ctypes import wintypes

from ghosthand.types import WinEventRecord
from ghosthand.win32 import api

_OWN_PID = os.getpid()

_EVENT_NAMES: dict[int, str] = {
    api.EVENT_SYSTEM_FOREGROUND: "system.foreground",
    api.EVENT_SYSTEM_MINIMIZESTART: "system.minimize_start",
    api.EVENT_SYSTEM_MINIMIZEEND: "system.minimize_end",
    api.EVENT_OBJECT_CREATE: "object.create",
    api.EVENT_OBJECT_DESTROY: "object.destroy",
    api.EVENT_OBJECT_SHOW: "object.show",
    api.EVENT_OBJECT_HIDE: "object.hide",
    api.EVENT_OBJECT_FOCUS: "object.focus",
    api.EVENT_OBJECT_LOCATIONCHANGE: "object.location_change",
    api.EVENT_OBJECT_VALUECHANGE: "object.value_change",
}

# Structural UI transition events (excludes continuous animation/cursor/video-clock noise)
_STRUCTURAL_EVENT_IDS: frozenset[int] = frozenset(
    {
        api.EVENT_SYSTEM_FOREGROUND,
        api.EVENT_SYSTEM_MINIMIZESTART,
        api.EVENT_SYSTEM_MINIMIZEEND,
        api.EVENT_OBJECT_CREATE,
        api.EVENT_OBJECT_DESTROY,
        api.EVENT_OBJECT_FOCUS,
        api.EVENT_OBJECT_VALUECHANGE,
    }
)


class WinEventMonitor:
    """Runs a dedicated Win32 message pump for SetWinEventHook notifications."""

    def __init__(self, max_events: int = 512) -> None:
        self._events: deque[WinEventRecord] = deque(maxlen=max_events)
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._thread_id: int = 0
        self._ready = threading.Event()
        self._stop_requested = threading.Event()
        self._hooks: list[int] = []
        self._proc_ref: object | None = None
        self._last_structural_ts_ms: int = 0

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, timeout_s: float = 2.0) -> None:
        if self.is_running:
            return
        self._stop_requested.clear()
        self._ready.clear()
        self._thread = threading.Thread(
            target=self._run_loop, name="ghosthand-winevent", daemon=True
        )
        self._thread.start()
        self._ready.wait(timeout=timeout_s)

    def stop(self) -> None:
        self._stop_requested.set()
        if self._thread_id:
            api.user32.PostThreadMessageW(self._thread_id, api.WM_QUIT, 0, 0)
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.5)
        self._thread = None
        self._thread_id = 0

    def latest_timestamp_ms(self) -> int:
        with self._lock:
            return self._events[-1].timestamp_ms if self._events else 0

    def latest_structural_timestamp_ms(self) -> int:
        """Timestamp of the most recent structural UI transition (ignores animation/cursor location noise)."""
        with self._lock:
            return self._last_structural_ts_ms

    def events_since(self, since_ms: int) -> list[WinEventRecord]:
        with self._lock:
            return [e for e in self._events if e.timestamp_ms > since_ms]

    def structural_events_since(self, since_ms: int) -> list[WinEventRecord]:
        with self._lock:
            return [
                e
                for e in self._events
                if e.timestamp_ms > since_ms and e.event_id in _STRUCTURAL_EVENT_IDS
            ]

    def recent_events(self, limit: int = 50) -> list[WinEventRecord]:
        with self._lock:
            return list(self._events)[-limit:]

    def _on_event(
        self,
        _hook: int,
        event_id: int,
        hwnd: int,
        id_object: int,
        id_child: int,
        _event_thread: int,
        _event_time: int,
    ) -> None:
        pid = wintypes.DWORD(0)
        if hwnd:
            api.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        # Always ignore events originating from GhostHand's own VisualFX/HUD process
        if int(pid.value) == _OWN_PID:
            return
        ev_int = int(event_id)
        ts_ms = int(time.time() * 1000)
        record = WinEventRecord(
            timestamp_ms=ts_ms,
            event_id=ev_int,
            event_name=_EVENT_NAMES.get(ev_int, f"0x{ev_int:04x}"),
            hwnd=int(hwnd or 0),
            object_id=int(id_object),
            child_id=int(id_child),
            pid=int(pid.value),
        )
        with self._lock:
            self._events.append(record)
            if ev_int in _STRUCTURAL_EVENT_IDS:
                self._last_structural_ts_ms = ts_ms

    def _run_loop(self) -> None:
        self._thread_id = int(api.kernel32.GetCurrentThreadId())
        cb = api.WINEVENT_PROC(self._on_event)
        self._proc_ref = cb
        flags = api.WINEVENT_OUTOFCONTEXT | api.WINEVENT_SKIPOWNPROCESS

        ranges = [
            (api.EVENT_SYSTEM_FOREGROUND, api.EVENT_SYSTEM_MINIMIZEEND),
            (api.EVENT_OBJECT_CREATE, api.EVENT_OBJECT_VALUECHANGE),
        ]
        for ev_min, ev_max in ranges:
            hook = api.user32.SetWinEventHook(ev_min, ev_max, None, cb, 0, 0, flags)
            if hook:
                self._hooks.append(int(hook))

        self._ready.set()
        msg = api.MSG()
        try:
            while not self._stop_requested.is_set():
                ret = api.user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret <= 0:
                    break
                api.user32.TranslateMessage(ctypes.byref(msg))
                api.user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            for hook in self._hooks:
                api.user32.UnhookWinEvent(hook)
            self._hooks.clear()
            self._proc_ref = None
