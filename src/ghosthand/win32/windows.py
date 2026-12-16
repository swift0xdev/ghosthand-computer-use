"""Win32 window enumeration, DWM extended bounds, process metadata, and lifecycle control."""

from __future__ import annotations

import ctypes
import os
import time
from ctypes import wintypes

from ghosthand.errors import Win32Error
from ghosthand.types import Rect, WindowInfo
from ghosthand.win32 import api
from ghosthand.win32.dpi import ensure_dpi_awareness, get_window_dpi
from ghosthand.win32.monitors import enumerate_monitors

_IGNORED_SYSTEM_CLASSES = frozenset(
    {
        "Progman",
        "WorkerW",
        "Shell_TrayWnd",
        "Shell_SecondaryTrayWnd",
        "Windows.UI.Core.CoreWindow",
        "ApplicationFrameWindow",
    }
)


def _get_window_text(hwnd: int) -> str:
    length = api.user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 2)
    api.user32.GetWindowTextW(hwnd, buf, length + 2)
    return buf.value


def _get_class_name(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    n = api.user32.GetClassNameW(hwnd, buf, 256)
    return buf.value[:n] if n > 0 else ""


def _get_process_executable(pid: int) -> tuple[str, str]:
    if pid <= 0:
        return "", ""
    handle = api.kernel32.OpenProcess(api.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return "", ""
    try:
        size = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(1024)
        if api.kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            exe_path = buf.value
            return os.path.basename(exe_path), exe_path
        return "", ""
    finally:
        api.kernel32.CloseHandle(handle)


def _get_dwm_bounds(hwnd: int) -> Rect:
    rect = api.RECT()
    hr = api.dwmapi.DwmGetWindowAttribute(
        hwnd,
        api.DWMWA_EXTENDED_FRAME_BOUNDS,
        ctypes.byref(rect),
        ctypes.sizeof(rect),
    )
    if hr != 0:
        api.user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return Rect(left=rect.left, top=rect.top, right=rect.right, bottom=rect.bottom)


def _get_client_bounds(hwnd: int) -> Rect | None:
    crect = api.RECT()
    if not api.user32.GetClientRect(hwnd, ctypes.byref(crect)):
        return None
    tl = api.POINT(crect.left, crect.top)
    br = api.POINT(crect.right, crect.bottom)
    if not api.user32.ClientToScreen(hwnd, ctypes.byref(tl)):
        return None
    if not api.user32.ClientToScreen(hwnd, ctypes.byref(br)):
        return None
    return Rect(left=tl.x, top=tl.y, right=br.x, bottom=br.y)


def _is_cloaked(hwnd: int) -> bool:
    cloaked = wintypes.DWORD(0)
    hr = api.dwmapi.DwmGetWindowAttribute(
        hwnd,
        api.DWMWA_CLOAKED,
        ctypes.byref(cloaked),
        ctypes.sizeof(cloaked),
    )
    return hr == 0 and cloaked.value != 0


def _resolve_monitor_index(bounds: Rect, monitors: list) -> int | None:
    best_idx: int | None = None
    best_area = 0
    for mon in monitors:
        inter = mon.bounds.intersection(bounds)
        area = inter.area if inter else 0
        if area > best_area:
            best_area = area
            best_idx = mon.index
    return best_idx


def _build_window_info(
    hwnd: int,
    z_order: int,
    foreground_hwnd: int,
    monitors: list,
    desktop_bridge: object | None = None,
) -> WindowInfo | None:
    if not api.user32.IsWindow(hwnd):
        return None
    pid_dword = wintypes.DWORD(0)
    tid = int(api.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid_dword)))
    pid = int(pid_dword.value)
    title = _get_window_text(hwnd)
    class_name = _get_class_name(hwnd)
    process_name, exe_path = _get_process_executable(pid)
    bounds = _get_dwm_bounds(hwnd)
    client_bounds = _get_client_bounds(hwnd)
    is_visible = bool(api.user32.IsWindowVisible(hwnd))
    is_minimized = bool(api.user32.IsIconic(hwnd))
    is_maximized = bool(api.user32.IsZoomed(hwnd))
    is_cloaked = _is_cloaked(hwnd)
    dpi = get_window_dpi(hwnd)

    desktop_id: str | None = None
    is_on_current_desktop = True
    if desktop_bridge is not None:
        try:
            is_on_current_desktop = desktop_bridge.is_window_on_current_desktop(hwnd)  # type: ignore[attr-defined]
            desktop_id = desktop_bridge.get_window_desktop_id(hwnd)  # type: ignore[attr-defined]
        except Exception:
            pass

    return WindowInfo(
        hwnd=hwnd,
        pid=pid,
        tid=tid,
        title=title,
        class_name=class_name,
        process_name=process_name,
        executable_path=exe_path,
        bounds=bounds,
        client_bounds=client_bounds,
        is_visible=is_visible,
        is_minimized=is_minimized,
        is_maximized=is_maximized,
        is_foreground=(hwnd == foreground_hwnd),
        is_cloaked=is_cloaked,
        z_order=z_order,
        monitor_index=_resolve_monitor_index(bounds, monitors),
        dpi=dpi,
        desktop_id=desktop_id,
        is_on_current_desktop=is_on_current_desktop,
    )


def enumerate_windows(
    *,
    include_invisible: bool = False,
    include_cloaked: bool = False,
    include_empty_titles: bool = False,
    include_tool_windows: bool = False,
    desktop_bridge: object | None = None,
) -> list[WindowInfo]:
    """Enumerate top-level Windows in Z-order with DWM-accurate bounds."""
    ensure_dpi_awareness()
    monitors = enumerate_monitors()
    fg = int(api.user32.GetForegroundWindow() or 0)
    raw_hwnds: list[int] = []

    def _enum_cb(hwnd: int, _lparam: int) -> int:
        raw_hwnds.append(int(hwnd))
        return 1

    cb = api.ENUM_WINDOWS_PROC(_enum_cb)
    api.user32.EnumWindows(cb, 0)

    windows: list[WindowInfo] = []
    for z_idx, hwnd in enumerate(raw_hwnds):
        if not include_invisible and not api.user32.IsWindowVisible(hwnd):
            continue
        if not include_tool_windows:
            ex_style = api.user32.GetWindowLongW(hwnd, api.GWL_EXSTYLE)
            if ex_style & api.WS_EX_TOOLWINDOW:
                continue
        info = _build_window_info(
            hwnd, z_idx, fg, monitors, desktop_bridge=desktop_bridge
        )
        if info is None:
            continue
        if not include_cloaked and info.is_cloaked:
            continue
        if not include_empty_titles and not info.title.strip():
            continue
        if info.class_name in _IGNORED_SYSTEM_CLASSES and not info.title.strip():
            continue
        if not info.is_minimized and info.bounds.is_empty():
            continue
        windows.append(info)
    return windows


def get_window_info(hwnd: int) -> WindowInfo | None:
    ensure_dpi_awareness()
    if not api.user32.IsWindow(hwnd):
        return None
    monitors = enumerate_monitors()
    fg = int(api.user32.GetForegroundWindow() or 0)
    return _build_window_info(hwnd, 0, fg, monitors)


def get_foreground_window_info() -> WindowInfo | None:
    ensure_dpi_awareness()
    fg = int(api.user32.GetForegroundWindow() or 0)
    if not fg:
        return None
    return get_window_info(fg)


def find_windows(
    *,
    title_contains: str | None = None,
    process_name: str | None = None,
    hwnd: int | None = None,
) -> list[WindowInfo]:
    if hwnd is not None:
        info = get_window_info(hwnd)
        return [info] if info else []
    results = enumerate_windows(include_cloaked=False)
    if title_contains:
        needle = title_contains.lower()
        results = [w for w in results if needle in w.title.lower()]
    if process_name:
        pneedle = process_name.lower()
        results = [w for w in results if pneedle in w.process_name.lower()]
    return results


def focus_window(hwnd: int) -> bool:
    """Reliably bring a window to foreground even across Windows focus lock rules."""
    ensure_dpi_awareness()
    if not api.user32.IsWindow(hwnd):
        raise Win32Error(
            f"Window handle {hwnd} is not valid",
            hint="Call list_windows or observe_desktop to obtain a current hwnd.",
        )
    if api.user32.IsIconic(hwnd):
        api.user32.ShowWindow(hwnd, api.SW_RESTORE)
        time.sleep(0.05)

    fg = int(api.user32.GetForegroundWindow() or 0)
    if fg == hwnd:
        return True

    cur_tid = api.kernel32.GetCurrentThreadId()
    fg_tid = (
        api.user32.GetWindowThreadProcessId(fg, None) if fg else 0
    )
    attached = False
    try:
        if fg_tid and fg_tid != cur_tid:
            attached = bool(api.user32.AttachThreadInput(cur_tid, fg_tid, True))
        api.user32.BringWindowToTop(hwnd)
        api.user32.SetForegroundWindow(hwnd)
    finally:
        if attached and fg_tid:
            api.user32.AttachThreadInput(cur_tid, fg_tid, False)

    time.sleep(0.03)
    return int(api.user32.GetForegroundWindow() or 0) == hwnd


def minimize_window(hwnd: int) -> bool:
    if not api.user32.IsWindow(hwnd):
        raise Win32Error(f"Invalid hwnd: {hwnd}")
    return bool(api.user32.ShowWindow(hwnd, api.SW_SHOWMINIMIZED))


def maximize_window(hwnd: int) -> bool:
    if not api.user32.IsWindow(hwnd):
        raise Win32Error(f"Invalid hwnd: {hwnd}")
    # Under Windows & tiling WMs (e.g. GlazeWM), maximizing a minimized window directly often
    # only restores it into a tiled slot. Restore first, then maximize via ShowWindow and
    # fallback to WM_SYSCOMMAND(SC_MAXIMIZE) if still not zoomed.
    if api.user32.IsIconic(hwnd):
        api.user32.ShowWindow(hwnd, api.SW_RESTORE)
        time.sleep(0.06)
    ok = bool(api.user32.ShowWindow(hwnd, api.SW_SHOWMAXIMIZED))
    if not api.user32.IsZoomed(hwnd):
        time.sleep(0.05)
        ok = bool(api.user32.ShowWindow(hwnd, api.SW_SHOWMAXIMIZED)) or ok
    if not api.user32.IsZoomed(hwnd):
        api.user32.PostMessageW(hwnd, api.WM_SYSCOMMAND, api.SC_MAXIMIZE, 0)
        time.sleep(0.08)
    return ok or bool(api.user32.IsZoomed(hwnd))


def restore_window(hwnd: int) -> bool:
    if not api.user32.IsWindow(hwnd):
        raise Win32Error(f"Invalid hwnd: {hwnd}")
    return bool(api.user32.ShowWindow(hwnd, api.SW_RESTORE))


def move_resize_window(
    hwnd: int,
    *,
    x: int | None = None,
    y: int | None = None,
    width: int | None = None,
    height: int | None = None,
) -> bool:
    if not api.user32.IsWindow(hwnd):
        raise Win32Error(f"Invalid hwnd: {hwnd}")
    info = get_window_info(hwnd)
    if info is None:
        return False
    target_x = info.bounds.left if x is None else x
    target_y = info.bounds.top if y is None else y
    target_w = info.bounds.width if width is None else max(100, width)
    target_h = info.bounds.height if height is None else max(80, height)
    flags = api.SWP_NOZORDER | api.SWP_NOACTIVATE
    return bool(
        api.user32.SetWindowPos(hwnd, None, target_x, target_y, target_w, target_h, flags)
    )


def close_window(hwnd: int) -> bool:
    if not api.user32.IsWindow(hwnd):
        raise Win32Error(f"Invalid hwnd: {hwnd}")
    return bool(api.user32.PostMessageW(hwnd, api.WM_CLOSE, 0, 0))
