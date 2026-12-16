"""Optional Windows.Graphics.Capture (WGC / Direct3D11) hardware-accelerated capture backend."""

from __future__ import annotations

import ctypes
from dataclasses import dataclass
import importlib.util
import sys
import threading
import time
from typing import Any

from PIL import Image

from ghosthand.errors import CaptureError
from ghosthand.types import Rect
from ghosthand.win32.monitors import enumerate_monitors, get_virtual_screen_rect
from ghosthand.win32.windows import get_window_info

_MIN_WGC_BUILD = 18362  # Windows 10 1903+


@dataclass(frozen=True, slots=True)
class WGCCapability:
    os_supported: bool
    d3d11_available: bool
    backend_library: str  # "windows_capture" | "winrt" | "none"
    available: bool
    note: str


def _spec_exists(module_name: str) -> bool:
    try:
        return importlib.util.find_spec(module_name) is not None
    except (ModuleNotFoundError, ValueError):
        return False


def probe_wgc_capability() -> WGCCapability:
    """Detect whether Direct3D11 + Windows.Graphics.Capture is usable on this host."""
    if sys.platform != "win32":
        return WGCCapability(False, False, "none", False, "Non-Windows platform")

    winver = sys.getwindowsversion()
    os_ok = winver.major >= 10 and winver.build >= _MIN_WGC_BUILD
    d3d11_ok = False
    try:
        ctypes.WinDLL("d3d11")
        d3d11_ok = True
    except OSError:
        d3d11_ok = False

    if _spec_exists("windows_capture"):
        avail = os_ok and d3d11_ok
        return WGCCapability(
            os_supported=os_ok,
            d3d11_available=d3d11_ok,
            backend_library="windows_capture",
            available=avail,
            note="windows-capture D3D11 WGC backend ready" if avail else "OS/D3D11 prerequisite missing",
        )

    if _spec_exists("winrt.windows.graphics.capture"):
        return WGCCapability(
            os_supported=os_ok,
            d3d11_available=d3d11_ok,
            backend_library="winrt",
            available=False,
            note="winrt WGC metadata present; install ghosthand-computer-use[wgc] for zero-copy capture",
        )

    return WGCCapability(
        os_supported=os_ok,
        d3d11_available=d3d11_ok,
        backend_library="none",
        available=False,
        note="Install optional extra `ghosthand-computer-use[wgc]` to enable D3D11 WGC capture",
    )


class WGCCaptureBackend:
    """Optional zero-copy Windows.Graphics.Capture single-frame grabber via `windows-capture`."""

    def __init__(self) -> None:
        self._capability: WGCCapability | None = None

    def capability(self) -> WGCCapability:
        if self._capability is None:
            self._capability = probe_wgc_capability()
        return self._capability

    def is_available(self) -> bool:
        return self.capability().available

    def capture_monitor(
        self, monitor_index: int = 0, *, timeout_s: float = 1.5
    ) -> tuple[Image.Image, Rect, float] | None:
        """Capture a single monitor frame via Windows.Graphics.Capture if `[wgc]` extra is installed."""
        if not self.is_available():
            return None
        monitors = enumerate_monitors()
        target = next((m for m in monitors if m.index == monitor_index), monitors[0] if monitors else None)
        bounds = target.bounds if target else get_virtual_screen_rect()
        # windows-capture monitor_index is 1-based
        img, elapsed = self._grab_single_frame(
            monitor_index=(target.index + 1) if target else 1,
            window_name=None,
            timeout_s=timeout_s,
        )
        if img is None:
            return None
        return img, bounds, elapsed

    def capture_window(
        self, hwnd: int, *, timeout_s: float = 1.5
    ) -> tuple[Image.Image, Rect, float] | None:
        """Capture a single window frame via Windows.Graphics.Capture if `[wgc]` extra is installed."""
        if not self.is_available():
            return None
        info = get_window_info(hwnd)
        if info is None or info.is_minimized or info.bounds.is_empty() or not info.title:
            return None
        img, elapsed = self._grab_single_frame(
            monitor_index=None,
            window_name=info.title,
            timeout_s=timeout_s,
        )
        if img is None:
            return None
        return img, info.bounds, elapsed

    def _grab_single_frame(
        self,
        *,
        monitor_index: int | None,
        window_name: str | None,
        timeout_s: float,
    ) -> tuple[Image.Image | None, float]:
        cap = self.capability()
        if cap.backend_library != "windows_capture" or not cap.available:
            return None, 0.0

        t0 = time.perf_counter()
        try:
            from windows_capture import Frame, InternalCaptureControl, WindowsCapture
        except Exception as exc:
            raise CaptureError(f"Failed importing windows_capture WGC backend: {exc}") from exc

        done = threading.Event()
        holder: dict[str, Any] = {"image": None, "error": None}

        kwargs: dict[str, Any] = {
            "cursor_capture": False,
            "draw_border": False,
        }
        if window_name is not None:
            kwargs["window_name"] = window_name
        else:
            kwargs["monitor_index"] = monitor_index or 1

        session = WindowsCapture(**kwargs)

        @session.event
        def on_frame_arrived(frame: Frame, capture_control: InternalCaptureControl) -> None:
            try:
                bgr_frame = frame.convert_to_bgr()
                buf = bgr_frame.frame_buffer
                h, w = int(buf.shape[0]), int(buf.shape[1])
                raw_bytes = buf.tobytes()
                holder["image"] = Image.frombytes("RGB", (w, h), raw_bytes, "raw", "BGR")
            except Exception as exc:
                holder["error"] = exc
            finally:
                done.set()
                capture_control.stop()

        @session.event
        def on_closed() -> None:
            done.set()

        worker = threading.Thread(target=session.start, name="ghosthand-wgc-shot", daemon=True)
        worker.start()
        done.wait(timeout=timeout_s)
        worker.join(timeout=0.5)

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        if holder["error"] is not None:
            return None, elapsed_ms
        return holder["image"], elapsed_ms
