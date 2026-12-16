"""Native Win32, DWM, Shcore, COM, and WinEvent bindings."""

from __future__ import annotations

from ghosthand.win32.clipboard import get_clipboard_text, set_clipboard_text
from ghosthand.win32.dpi import (
    ensure_dpi_awareness,
    logical_to_physical_point,
    normalized_to_physical_point,
    physical_to_logical_point,
    physical_to_normalized_point,
    physical_to_normalized_rect,
)
from ghosthand.win32.events import WinEventMonitor
from ghosthand.win32.launcher import SnapPosition, compute_snap_rect, launch_app, snap_window
from ghosthand.win32.monitors import (
    enumerate_monitors,
    get_primary_monitor,
    get_virtual_screen_rect,
    monitor_for_point,
    monitor_for_rect,
)
from ghosthand.win32.virtual_desktop import VirtualDesktopBridge
from ghosthand.win32.windows import (
    close_window,
    enumerate_windows,
    find_windows,
    focus_window,
    get_foreground_window_info,
    get_window_info,
    maximize_window,
    minimize_window,
    move_resize_window,
    restore_window,
)

__all__ = [
    "SnapPosition",
    "WinEventMonitor",
    "VirtualDesktopBridge",
    "close_window",
    "compute_snap_rect",
    "ensure_dpi_awareness",
    "enumerate_monitors",
    "enumerate_windows",
    "find_windows",
    "focus_window",
    "get_clipboard_text",
    "get_foreground_window_info",
    "get_primary_monitor",
    "get_virtual_screen_rect",
    "get_window_info",
    "launch_app",
    "logical_to_physical_point",
    "maximize_window",
    "minimize_window",
    "monitor_for_point",
    "monitor_for_rect",
    "move_resize_window",
    "normalized_to_physical_point",
    "physical_to_logical_point",
    "physical_to_normalized_point",
    "physical_to_normalized_rect",
    "restore_window",
    "set_clipboard_text",
    "snap_window",
]
