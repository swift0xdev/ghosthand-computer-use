"""Multi-monitor enumeration, virtual screen geometry, and per-monitor DPI."""

from __future__ import annotations

import ctypes
from ctypes import wintypes

from ghosthand.types import MonitorInfo, Point, Rect
from ghosthand.win32 import api
from ghosthand.win32.dpi import ensure_dpi_awareness


def get_virtual_screen_rect() -> Rect:
    ensure_dpi_awareness()
    left = api.user32.GetSystemMetrics(api.SM_XVIRTUALSCREEN)
    top = api.user32.GetSystemMetrics(api.SM_YVIRTUALSCREEN)
    width = api.user32.GetSystemMetrics(api.SM_CXVIRTUALSCREEN)
    height = api.user32.GetSystemMetrics(api.SM_CYVIRTUALSCREEN)
    if width <= 0 or height <= 0:
        width = max(1, api.user32.GetSystemMetrics(api.SM_CXSCREEN))
        height = max(1, api.user32.GetSystemMetrics(api.SM_CYSCREEN))
        left = 0
        top = 0
    return Rect(left=left, top=top, right=left + width, bottom=top + height)


def enumerate_monitors() -> list[MonitorInfo]:
    ensure_dpi_awareness()
    results: list[MonitorInfo] = []

    def _callback(
        hmonitor: int,
        _hdc: int,
        _lprc: ctypes.POINTER(api.RECT),  # type: ignore[valid-type]
        _lparam: int,
    ) -> int:
        info = api.MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(api.MONITORINFOEXW)
        if not api.user32.GetMonitorInfoW(hmonitor, ctypes.byref(info)):
            return 1

        dpi_x = wintypes.UINT(96)
        dpi_y = wintypes.UINT(96)
        try:
            hr = api.shcore.GetDpiForMonitor(
                hmonitor,
                api.MDT_EFFECTIVE_DPI,
                ctypes.byref(dpi_x),
                ctypes.byref(dpi_y),
            )
            if hr != 0:
                dpi_x.value = 96
                dpi_y.value = 96
        except Exception:
            dpi_x.value = 96
            dpi_y.value = 96

        bounds = Rect(
            left=info.rcMonitor.left,
            top=info.rcMonitor.top,
            right=info.rcMonitor.right,
            bottom=info.rcMonitor.bottom,
        )
        work = Rect(
            left=info.rcWork.left,
            top=info.rcWork.top,
            right=info.rcWork.right,
            bottom=info.rcWork.bottom,
        )
        results.append(
            MonitorInfo(
                index=len(results),
                device_name=info.szDevice,
                handle=int(hmonitor or 0),
                bounds=bounds,
                work_area=work,
                dpi_x=int(dpi_x.value),
                dpi_y=int(dpi_y.value),
                scale_factor=round(dpi_x.value / 96.0, 4),
                is_primary=bool(info.dwFlags & api.MONITORINFOF_PRIMARY),
            )
        )
        return 1

    cb = api.MONITOR_ENUM_PROC(_callback)
    api.user32.EnumDisplayMonitors(None, None, cb, 0)
    return results


def get_primary_monitor() -> MonitorInfo | None:
    monitors = enumerate_monitors()
    for mon in monitors:
        if mon.is_primary:
            return mon
    return monitors[0] if monitors else None


def monitor_for_point(point: Point) -> MonitorInfo | None:
    monitors = enumerate_monitors()
    for mon in monitors:
        if mon.bounds.contains(point.x, point.y):
            return mon
    return get_primary_monitor()


def monitor_for_rect(rect: Rect) -> MonitorInfo | None:
    monitors = enumerate_monitors()
    best: MonitorInfo | None = None
    best_area = -1
    for mon in monitors:
        inter = mon.bounds.intersection(rect)
        area = inter.area if inter else 0
        if area > best_area:
            best_area = area
            best = mon
    return best or get_primary_monitor()
