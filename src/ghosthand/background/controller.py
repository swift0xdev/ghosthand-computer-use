"""Non-intrusive background window input via PostMessageW (no cursor hijack, no focus steal)."""

from __future__ import annotations

import ctypes
import time
from typing import Literal

from ghosthand.errors import InputError, Win32Error
from ghosthand.input.scancodes import resolve_key
from ghosthand.types import Point
from ghosthand.win32 import api


def pack_lparam_xy(x: int, y: int) -> int:
    """Pack signed 16-bit client (x, y) into Win32 LPARAM."""
    return ((y & 0xFFFF) << 16) | (x & 0xFFFF)


def pack_key_lparam(
    scancode: int,
    *,
    repeat: int = 1,
    extended: bool = False,
    key_up: bool = False,
) -> int:
    """Build Win32 WM_KEYDOWN / WM_KEYUP LPARAM bitfield."""
    val = (repeat & 0xFFFF) | ((scancode & 0xFF) << 16)
    if extended:
        val |= 1 << 24
    if key_up:
        val |= (1 << 30) | (1 << 31)
    return val


class BackgroundController:
    """Dispatches mouse & keyboard messages straight to an HWND without moving the user's cursor."""

    def _assert_window(self, hwnd: int) -> None:
        if not hwnd or not api.user32.IsWindow(hwnd):
            raise Win32Error(
                f"Background target hwnd {hwnd} is not a valid window",
                hint="Call list_windows to inspect valid window handles.",
            )

    def screen_to_client(self, hwnd: int, screen_x: int, screen_y: int) -> Point:
        self._assert_window(hwnd)
        pt = api.POINT(screen_x, screen_y)
        if not api.user32.ScreenToClient(hwnd, ctypes.byref(pt)):
            raise Win32Error(f"ScreenToClient failed for hwnd={hwnd}")
        return Point(x=int(pt.x), y=int(pt.y))

    def click(
        self,
        hwnd: int,
        client_x: int,
        client_y: int,
        *,
        button: Literal["left", "right", "middle"] = "left",
        clicks: int = 1,
    ) -> None:
        self._assert_window(hwnd)
        lparam = pack_lparam_xy(client_x, client_y)
        if button == "left":
            down_msg, up_msg, w_mk = api.WM_LBUTTONDOWN, api.WM_LBUTTONUP, api.MK_LBUTTON
        elif button == "right":
            down_msg, up_msg, w_mk = api.WM_RBUTTONDOWN, api.WM_RBUTTONUP, api.MK_RBUTTON
        elif button == "middle":
            down_msg, up_msg, w_mk = api.WM_MBUTTONDOWN, api.WM_MBUTTONUP, api.MK_MBUTTON
        else:
            raise InputError(f"Unsupported background click button: {button}")

        api.user32.PostMessageW(hwnd, api.WM_MOUSEMOVE, 0, lparam)
        for i in range(max(1, clicks)):
            if not api.user32.PostMessageW(hwnd, down_msg, w_mk, lparam):
                raise Win32Error(f"PostMessageW failed for {button} down on hwnd={hwnd}")
            time.sleep(0.015)
            api.user32.PostMessageW(hwnd, up_msg, 0, lparam)
            if i < clicks - 1:
                time.sleep(0.04)

    def scroll(
        self,
        hwnd: int,
        client_x: int,
        client_y: int,
        *,
        delta_y: int = -3,
    ) -> None:
        self._assert_window(hwnd)
        wheel_delta = (delta_y * 120) & 0xFFFF
        wparam = wheel_delta << 16
        lparam = pack_lparam_xy(client_x, client_y)
        if not api.user32.PostMessageW(hwnd, api.WM_MOUSEWHEEL, wparam, lparam):
            raise Win32Error(f"PostMessageW WM_MOUSEWHEEL failed on hwnd={hwnd}")

    def press_key(self, hwnd: int, key: str) -> None:
        self._assert_window(hwnd)
        spec = resolve_key(key)
        lp_down = pack_key_lparam(spec.scancode, extended=spec.extended, key_up=False)
        lp_up = pack_key_lparam(spec.scancode, extended=spec.extended, key_up=True)
        if not api.user32.PostMessageW(hwnd, api.WM_KEYDOWN, spec.vk, lp_down):
            raise Win32Error(f"PostMessageW WM_KEYDOWN failed on hwnd={hwnd}")
        time.sleep(0.015)
        api.user32.PostMessageW(hwnd, api.WM_KEYUP, spec.vk, lp_up)

    def type_text(self, hwnd: int, text: str, *, press_enter: bool = False) -> int:
        self._assert_window(hwnd)
        sent = 0
        for ch in text:
            if ch == "\n":
                self.press_key(hwnd, "enter")
                sent += 1
                continue
            raw = ch.encode("utf-16-le")
            for i in range(0, len(raw), 2):
                unit = int.from_bytes(raw[i : i + 2], "little")
                if not api.user32.PostMessageW(hwnd, api.WM_CHAR, unit, 1):
                    raise Win32Error(f"PostMessageW WM_CHAR failed on hwnd={hwnd}")
                sent += 1
        if press_enter:
            time.sleep(0.015)
            self.press_key(hwnd, "enter")
        return sent
