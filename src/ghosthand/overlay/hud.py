"""Win32 WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST live debug HUD."""

from __future__ import annotations

import ctypes
import threading
from collections.abc import Sequence

from ghosthand.types import Point, Rect, UIElement
from ghosthand.win32 import api
from ghosthand.win32.dpi import ensure_dpi_awareness
from ghosthand.win32.monitors import get_virtual_screen_rect

_COLORKEY = 0x00010101  # Near-black color key for transparent background


class DebugHUD:
    """Click-through topmost Win32 overlay showing active target boxes, crosshairs, and status."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._elements: list[UIElement] = []
        self._cursor_target: Point | None = None
        self._status_text: str = "GhostHand HUD Ready"
        self._bounds: Rect = Rect(left=0, top=0, right=1920, bottom=1080)
        self._thread: threading.Thread | None = None
        self._hwnd: int = 0
        self._ready = threading.Event()
        self._stop = threading.Event()
        self._wndproc_ref: object | None = None

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, timeout_s: float = 2.0) -> bool:
        if self.is_running:
            return True
        ensure_dpi_awareness()
        self._bounds = get_virtual_screen_rect()
        self._stop.clear()
        self._ready.clear()
        self._thread = threading.Thread(
            target=self._run_loop, name="ghosthand-hud", daemon=True
        )
        self._thread.start()
        self._ready.wait(timeout=timeout_s)
        return self._hwnd != 0

    def stop(self) -> None:
        self._stop.set()
        if self._hwnd:
            api.user32.PostMessageW(self._hwnd, api.WM_CLOSE, 0, 0)
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.5)
        self._thread = None
        self._hwnd = 0

    def update(
        self,
        *,
        elements: Sequence[UIElement] | None = None,
        cursor_target: Point | None = None,
        status_text: str | None = None,
    ) -> None:
        with self._lock:
            if elements is not None:
                self._elements = [e for e in elements if not e.is_offscreen and not e.bounds.is_empty()]
            if cursor_target is not None:
                self._cursor_target = cursor_target
            if status_text is not None:
                self._status_text = status_text
        if self._hwnd:
            api.user32.InvalidateRect(self._hwnd, None, True)

    def _run_loop(self) -> None:
        hinst = api.kernel32.GetModuleHandleW(None)
        class_name = f"GhostHandOverlay_{threading.get_ident()}"

        def _wndproc(hwnd: int, msg: int, wparam: int, lparam: int) -> int:
            if msg == api.WM_PAINT:
                self._on_paint(hwnd)
                return 0
            if msg == api.WM_CLOSE:
                api.user32.DestroyWindow(hwnd)
                return 0
            if msg == api.WM_DESTROY:
                api.user32.PostQuitMessage(0)
                return 0
            return int(api.user32.DefWindowProcW(hwnd, msg, wparam, lparam))

        wndproc_cb = api.WNDPROC(_wndproc)
        self._wndproc_ref = wndproc_cb

        wc = api.WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(api.WNDCLASSEXW)
        wc.lpfnWndProc = wndproc_cb
        wc.hInstance = hinst
        wc.lpszClassName = class_name
        atom = api.user32.RegisterClassExW(ctypes.byref(wc))
        if not atom:
            self._ready.set()
            return

        ex_style = (
            api.WS_EX_LAYERED
            | api.WS_EX_TRANSPARENT
            | api.WS_EX_TOPMOST
            | api.WS_EX_TOOLWINDOW
            | api.WS_EX_NOACTIVATE
        )
        hwnd = api.user32.CreateWindowExW(
            ex_style,
            class_name,
            "GhostHand HUD",
            api.WS_POPUP,
            self._bounds.left,
            self._bounds.top,
            self._bounds.width,
            self._bounds.height,
            None,
            None,
            hinst,
            None,
        )
        self._hwnd = int(hwnd or 0)
        if not self._hwnd:
            api.user32.UnregisterClassW(class_name, hinst)
            self._ready.set()
            return

        api.user32.SetLayeredWindowAttributes(self._hwnd, _COLORKEY, 230, api.LWA_COLORKEY | api.LWA_ALPHA)
        api.user32.ShowWindow(self._hwnd, api.SW_SHOW)
        self._ready.set()

        msg = api.MSG()
        try:
            while not self._stop.is_set():
                ret = api.user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret <= 0:
                    break
                api.user32.TranslateMessage(ctypes.byref(msg))
                api.user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            api.user32.UnregisterClassW(class_name, hinst)
            self._wndproc_ref = None

    def _on_paint(self, hwnd: int) -> None:
        ps = api.PAINTSTRUCT()
        hdc = api.user32.BeginPaint(hwnd, ctypes.byref(ps))
        if not hdc:
            return
        try:
            bg_brush = api.gdi32.CreateSolidBrush(_COLORKEY)
            full_rc = api.RECT(0, 0, self._bounds.width, self._bounds.height)
            api.user32.FillRect(hdc, ctypes.byref(full_rc), bg_brush)
            api.gdi32.DeleteObject(bg_brush)

            with self._lock:
                elements = list(self._elements[:80])
                cursor = self._cursor_target
                status = self._status_text

            pen_box = api.gdi32.CreatePen(0, 2, 0x0081B910)  # BGR emerald
            pen_target = api.gdi32.CreatePen(0, 3, 0x004444EF)  # BGR red
            old_pen = api.gdi32.SelectObject(hdc, pen_box) if pen_box else None
            try:
                api.gdi32.SetBkMode(hdc, 1)  # TRANSPARENT
                api.gdi32.SetTextColor(hdc, 0x00F8FAFC)

                ox, oy = self._bounds.left, self._bounds.top
                for el in elements:
                    x1 = el.bounds.left - ox
                    y1 = el.bounds.top - oy
                    x2 = el.bounds.right - ox
                    y2 = el.bounds.bottom - oy
                    api.gdi32.MoveToEx(hdc, x1, y1, None)
                    api.gdi32.LineTo(hdc, x2, y1)
                    api.gdi32.LineTo(hdc, x2, y2)
                    api.gdi32.LineTo(hdc, x1, y2)
                    api.gdi32.LineTo(hdc, x1, y1)
                    if el.som_id is not None:
                        trc = api.RECT(x1 + 2, max(0, y1 - 16), x1 + 60, y1 + 16)
                        api.user32.DrawTextW(hdc, f"#{el.som_id}", -1, ctypes.byref(trc), 0)

                if cursor is not None and pen_target:
                    api.gdi32.SelectObject(hdc, pen_target)
                    cx = cursor.x - ox
                    cy = cursor.y - oy
                    api.gdi32.MoveToEx(hdc, cx - 16, cy, None)
                    api.gdi32.LineTo(hdc, cx + 16, cy)
                    api.gdi32.MoveToEx(hdc, cx, cy - 16, None)
                    api.gdi32.LineTo(hdc, cx, cy + 16)

                banner_rc = api.RECT(16, 16, 560, 44)
                banner_brush = api.gdi32.CreateSolidBrush(0x002A170F)
                if banner_brush:
                    api.user32.FillRect(hdc, ctypes.byref(banner_rc), banner_brush)
                    api.gdi32.DeleteObject(banner_brush)
                api.user32.DrawTextW(hdc, f"  {status}", -1, ctypes.byref(banner_rc), 0x20 | 0x04)
            finally:
                if old_pen:
                    api.gdi32.SelectObject(hdc, old_pen)
                if pen_box:
                    api.gdi32.DeleteObject(pen_box)
                if pen_target:
                    api.gdi32.DeleteObject(pen_target)
        finally:
            api.user32.EndPaint(hwnd, ctypes.byref(ps))
