"""PerMonitorV2 DPI awareness and physical <-> logical <-> normalized (0..1000) math."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import threading

from ghosthand.types import NormalizedPoint, Point, Rect
from ghosthand.win32 import api

_DPI_LOCK = threading.Lock()
_DPI_INITIALIZED = False
_DPI_MODE = "unknown"


def ensure_dpi_awareness() -> str:
    """Enable Per-Monitor V2 DPI awareness once per process. Idempotent."""
    global _DPI_INITIALIZED, _DPI_MODE
    with _DPI_LOCK:
        if _DPI_INITIALIZED:
            return _DPI_MODE
        try:
            ok = bool(
                api.user32.SetProcessDpiAwarenessContext(
                    api.DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
                )
            )
            if ok:
                _DPI_MODE = "PerMonitorV2"
                _DPI_INITIALIZED = True
                return _DPI_MODE
        except Exception:
            pass

        try:
            hr = api.shcore.SetProcessDpiAwareness(api.PROCESS_PER_MONITOR_DPI_AWARE)
            if hr in (0, -2147024891):  # S_OK or E_ACCESSDENIED (already set)
                _DPI_MODE = "PerMonitor"
                _DPI_INITIALIZED = True
                return _DPI_MODE
        except Exception:
            pass

        try:
            if hasattr(api.user32, "SetProcessDPIAware") and bool(api.user32.SetProcessDPIAware()):
                _DPI_MODE = "SystemAware"
                _DPI_INITIALIZED = True
                return _DPI_MODE
        except Exception:
            pass

        _DPI_MODE = "SystemOrUnaware"
        _DPI_INITIALIZED = True
        return _DPI_MODE


def get_system_dpi() -> int:
    ensure_dpi_awareness()
    try:
        if hasattr(api.user32, "GetDpiForSystem"):
            dpi = int(api.user32.GetDpiForSystem())
            if dpi > 0:
                return dpi
    except Exception:
        pass
    return 96


def get_window_dpi(hwnd: int) -> int:
    ensure_dpi_awareness()
    try:
        if hasattr(api.user32, "GetDpiForWindow"):
            dpi = int(api.user32.GetDpiForWindow(hwnd))
            if dpi > 0:
                return dpi
    except Exception:
        pass
    try:
        hmon = api.user32.MonitorFromWindow(hwnd, api.MONITOR_DEFAULTTONEAREST)
        if hmon:
            dx = wintypes.UINT(96)
            dy = wintypes.UINT(96)
            if api.shcore.GetDpiForMonitor(hmon, api.MDT_EFFECTIVE_DPI, ctypes.byref(dx), ctypes.byref(dy)) == 0 and dx.value > 0:
                return int(dx.value)
    except Exception:
        pass
    return get_system_dpi()


def get_current_desktop_name() -> str:
    """Return the active Win32 thread desktop name (e.g. 'Default', 'Winlogon', or sandbox desktop)."""
    hdesk = api.user32.GetThreadDesktop(api.kernel32.GetCurrentThreadId())
    if not hdesk:
        return "unknown"
    buf = ctypes.create_unicode_buffer(256)
    needed = wintypes.DWORD(0)
    ok = api.user32.GetUserObjectInformationW(
        hdesk,
        api.UOI_NAME,
        buf,
        ctypes.sizeof(buf),
        ctypes.byref(needed),
    )
    return buf.value if ok and buf.value else "unknown"


def physical_to_logical_value(value: int, dpi: int) -> int:
    if dpi <= 0:
        return value
    return round(value * 96.0 / dpi)


def logical_to_physical_value(value: int, dpi: int) -> int:
    if dpi <= 0:
        return value
    return round(value * dpi / 96.0)


def physical_to_logical_point(point: Point, dpi: int) -> Point:
    return Point(
        x=physical_to_logical_value(point.x, dpi),
        y=physical_to_logical_value(point.y, dpi),
    )


def logical_to_physical_point(point: Point, dpi: int) -> Point:
    return Point(
        x=logical_to_physical_value(point.x, dpi),
        y=logical_to_physical_value(point.y, dpi),
    )


def clamp_norm(val: float) -> int:
    return max(0, min(1000, round(val)))


def physical_to_normalized_point(point: Point, reference_bounds: Rect) -> NormalizedPoint:
    """Map physical desktop coordinates into 0..1000 relative to reference_bounds."""
    w = max(1, reference_bounds.width)
    h = max(1, reference_bounds.height)
    nx = clamp_norm((point.x - reference_bounds.left) * 1000.0 / w)
    ny = clamp_norm((point.y - reference_bounds.top) * 1000.0 / h)
    return NormalizedPoint(x=nx, y=ny)


def normalized_to_physical_point(norm: NormalizedPoint, reference_bounds: Rect) -> Point:
    """Map normalized 0..1000 coordinates back to physical desktop pixels."""
    w = max(1, reference_bounds.width)
    h = max(1, reference_bounds.height)
    px = reference_bounds.left + round(norm.x * w / 1000.0)
    py = reference_bounds.top + round(norm.y * h / 1000.0)
    # Clamp inside reference bounds
    px = max(reference_bounds.left, min(reference_bounds.right - 1, px))
    py = max(reference_bounds.top, min(reference_bounds.bottom - 1, py))
    return Point(x=px, y=py)


def physical_to_normalized_rect(rect: Rect, reference_bounds: Rect) -> Rect:
    """Map a physical rectangle into 0..1000 normalized bounding box."""
    w = max(1, reference_bounds.width)
    h = max(1, reference_bounds.height)
    left = clamp_norm((rect.left - reference_bounds.left) * 1000.0 / w)
    top = clamp_norm((rect.top - reference_bounds.top) * 1000.0 / h)
    right = clamp_norm((rect.right - reference_bounds.left) * 1000.0 / w)
    bottom = clamp_norm((rect.bottom - reference_bounds.top) * 1000.0 / h)
    if right < left:
        right = left
    if bottom < top:
        bottom = top
    return Rect(left=left, top=top, right=right, bottom=bottom)
