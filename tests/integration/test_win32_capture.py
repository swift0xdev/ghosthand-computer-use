"""Live read-only Windows integration tests for Win32 monitors, windows, events, and capture."""

from __future__ import annotations

import time

import pytest

from ghosthand.capture.engine import CaptureEngine
from ghosthand.errors import CaptureError
from ghosthand.win32.dpi import ensure_dpi_awareness, get_current_desktop_name
from ghosthand.win32.events import WinEventMonitor
from ghosthand.win32.monitors import enumerate_monitors, get_virtual_screen_rect
from ghosthand.win32.virtual_desktop import VirtualDesktopBridge
from ghosthand.win32.windows import enumerate_windows, get_foreground_window_info


def _current_desktop_name() -> str:
    return get_current_desktop_name()


@pytest.mark.integration
def test_live_monitors_and_dpi() -> None:
    mode = ensure_dpi_awareness()
    assert mode in ("PerMonitorV2", "PerMonitor", "SystemOrUnaware")
    monitors = enumerate_monitors()
    assert len(monitors) >= 1
    assert any(m.is_primary for m in monitors)
    vrect = get_virtual_screen_rect()
    assert vrect.width > 0 and vrect.height > 0


@pytest.mark.integration
def test_live_windows_and_virtual_desktop() -> None:
    vdb = VirtualDesktopBridge()
    windows = enumerate_windows(desktop_bridge=vdb)
    desktop_name = _current_desktop_name()
    if desktop_name.lower() == "default":
        assert len(windows) >= 1
    else:
        # Isolated non-interactive desktops (e.g. sandbox exebox) may have 0 top-level windows
        assert isinstance(windows, list)

    fg = get_foreground_window_info()
    if fg is not None:
        assert fg.hwnd > 0
        assert fg.bounds.width >= 0


@pytest.mark.integration
def test_live_capture_desktop_and_winevent() -> None:
    engine = CaptureEngine()
    desktop_name = _current_desktop_name()
    try:
        img, rect, elapsed_ms = engine.capture_desktop()
        assert img.size == (rect.width, rect.height)
        assert elapsed_ms >= 0.0
    except CaptureError as exc:
        if desktop_name.lower() == "default":
            raise
        assert "Access is denied" in exc.message or "Screen capture failed" in exc.message

    monitor = WinEventMonitor()
    monitor.start()
    try:
        assert monitor.is_running
        time.sleep(0.05)
        _ = monitor.recent_events(10)
    finally:
        monitor.stop()
        assert not monitor.is_running
