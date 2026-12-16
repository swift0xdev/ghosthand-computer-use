"""Native screen and window capture engine (mss virtual/monitor/region + Win32 PrintWindow/BitBlt)."""

from __future__ import annotations

import ctypes
import time

import mss
from PIL import Image

from typing import Literal

from ghosthand.capture.wgc import WGCCaptureBackend
from ghosthand.errors import CaptureError
from ghosthand.types import Rect
from ghosthand.win32 import api
from ghosthand.win32.dpi import ensure_dpi_awareness
from ghosthand.win32.monitors import enumerate_monitors, get_virtual_screen_rect
from ghosthand.win32.windows import get_window_info


CaptureBackendMode = Literal["auto", "wgc", "mss", "print_window"]


class CaptureEngine:
    """Thread-safe capture engine supporting optional D3D11 WGC, mss, PrintWindow, and BitBlt."""

    def __init__(self, *, backend: CaptureBackendMode = "auto") -> None:
        self._backend: CaptureBackendMode = backend
        self._wgc = WGCCaptureBackend()

    @property
    def backend(self) -> CaptureBackendMode:
        return self._backend

    @property
    def wgc(self) -> WGCCaptureBackend:
        return self._wgc

    def capture_rect(self, rect: Rect) -> tuple[Image.Image, float]:
        ensure_dpi_awareness()
        if rect.is_empty():
            raise CaptureError(f"Cannot capture empty rectangle: {rect}")
        t0 = time.perf_counter()
        monitor_dict = {
            "left": rect.left,
            "top": rect.top,
            "width": rect.width,
            "height": rect.height,
        }
        try:
            with mss.MSS() as sct:
                shot = sct.grab(monitor_dict)
                img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
        except Exception as exc:
            fallback_img = self._bitblt_screen_rect(rect)
            if fallback_img is None:
                raise CaptureError(
                    f"Screen capture failed for {rect}: {exc}",
                    hint=(
                        "Ensure the server runs in an unlocked interactive Windows "
                        "desktop session (not a locked screen or isolated headless desktop)."
                    ),
                ) from exc
            img = fallback_img
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return img, elapsed_ms

    def capture_desktop(self) -> tuple[Image.Image, Rect, float]:
        rect = get_virtual_screen_rect()
        img, elapsed_ms = self.capture_rect(rect)
        return img, rect, elapsed_ms

    def capture_monitor(self, monitor_index: int = 0) -> tuple[Image.Image, Rect, float]:
        if self._backend in ("auto", "wgc") and self._wgc.is_available():
            wgc_res = self._wgc.capture_monitor(monitor_index)
            if wgc_res is not None:
                return wgc_res
        monitors = enumerate_monitors()
        if not monitors:
            return self.capture_desktop()
        target = next((m for m in monitors if m.index == monitor_index), monitors[0])
        img, elapsed_ms = self.capture_rect(target.bounds)
        return img, target.bounds, elapsed_ms

    def capture_window(
        self, hwnd: int, *, prefer_print_window: bool = True
    ) -> tuple[Image.Image, Rect, float]:
        ensure_dpi_awareness()
        info = get_window_info(hwnd)
        if info is None:
            raise CaptureError(f"Window handle {hwnd} does not exist")
        if info.is_minimized or info.bounds.is_empty():
            raise CaptureError(
                f"Window '{info.title}' ({hwnd}) is minimized or has empty bounds",
                hint="Restore or focus the window before capturing.",
            )

        if self._backend in ("auto", "wgc") and self._wgc.is_available():
            wgc_res = self._wgc.capture_window(hwnd)
            if wgc_res is not None:
                return wgc_res

        t0 = time.perf_counter()
        if prefer_print_window and self._backend != "mss":
            pw_img = self._print_window(hwnd, info.bounds.width, info.bounds.height)
            if pw_img is not None:
                elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                return pw_img, info.bounds, elapsed_ms

        img, elapsed_ms = self.capture_rect(info.bounds)
        return img, info.bounds, elapsed_ms

    def _print_window(self, hwnd: int, width: int, height: int) -> Image.Image | None:
        if width <= 0 or height <= 0:
            return None
        hdc_window = api.user32.GetWindowDC(hwnd)
        if not hdc_window:
            return None
        hdc_mem = 0
        hbitmap = 0
        old_obj = 0
        try:
            hdc_mem = api.gdi32.CreateCompatibleDC(hdc_window)
            if not hdc_mem:
                return None
            hbitmap = api.gdi32.CreateCompatibleBitmap(hdc_window, width, height)
            if not hbitmap:
                return None
            old_obj = api.gdi32.SelectObject(hdc_mem, hbitmap)

            ok = bool(
                api.user32.PrintWindow(hwnd, hdc_mem, api.PW_RENDERFULLCONTENT)
            )
            if not ok:
                ok = bool(api.user32.PrintWindow(hwnd, hdc_mem, 0))
            if not ok:
                return None

            return self._extract_bitmap(hdc_mem, hbitmap, width, height)
        finally:
            if old_obj and hdc_mem:
                api.gdi32.SelectObject(hdc_mem, old_obj)
            if hbitmap:
                api.gdi32.DeleteObject(hbitmap)
            if hdc_mem:
                api.gdi32.DeleteDC(hdc_mem)
            api.user32.ReleaseDC(hwnd, hdc_window)

    def _bitblt_screen_rect(self, rect: Rect) -> Image.Image | None:
        hdc_screen = api.user32.GetDC(None)
        if not hdc_screen:
            return None
        hdc_mem = 0
        hbitmap = 0
        old_obj = 0
        try:
            hdc_mem = api.gdi32.CreateCompatibleDC(hdc_screen)
            if not hdc_mem:
                return None
            hbitmap = api.gdi32.CreateCompatibleBitmap(
                hdc_screen, rect.width, rect.height
            )
            if not hbitmap:
                return None
            old_obj = api.gdi32.SelectObject(hdc_mem, hbitmap)
            ok = bool(
                api.gdi32.BitBlt(
                    hdc_mem,
                    0,
                    0,
                    rect.width,
                    rect.height,
                    hdc_screen,
                    rect.left,
                    rect.top,
                    api.SRCCOPY,
                )
            )
            if not ok:
                return None
            return self._extract_bitmap(hdc_mem, hbitmap, rect.width, rect.height)
        finally:
            if old_obj and hdc_mem:
                api.gdi32.SelectObject(hdc_mem, old_obj)
            if hbitmap:
                api.gdi32.DeleteObject(hbitmap)
            if hdc_mem:
                api.gdi32.DeleteDC(hdc_mem)
            api.user32.ReleaseDC(None, hdc_screen)

    def _extract_bitmap(
        self, hdc: int, hbitmap: int, width: int, height: int
    ) -> Image.Image | None:
        bmi = api.BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(api.BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = width
        bmi.bmiHeader.biHeight = -height  # top-down DIB
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0  # BI_RGB

        buf_size = width * height * 4
        buf = (ctypes.c_ubyte * buf_size)()
        lines = api.gdi32.GetDIBits(
            hdc, hbitmap, 0, height, buf, ctypes.byref(bmi), api.DIB_RGB_COLORS
        )
        if lines == 0:
            return None
        raw = bytes(buf)
        img = Image.frombuffer("RGBA", (width, height), raw, "raw", "BGRA", 0, 1)
        rgb = img.convert("RGB")
        # Guard against completely black PrintWindow frames on GPU-accelerated apps
        extrema = rgb.getextrema()
        if extrema == ((0, 0), (0, 0), (0, 0)):
            return None
        return rgb
