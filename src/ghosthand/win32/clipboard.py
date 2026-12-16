"""Safe Win32 CF_UNICODETEXT clipboard read/write with retry & GlobalLock guards."""

from __future__ import annotations

import ctypes
import time

from ghosthand.errors import Win32Error
from ghosthand.win32 import api


def _open_clipboard_retry(retries: int = 8, delay_s: float = 0.025) -> None:
    for attempt in range(retries):
        if api.user32.OpenClipboard(None):
            return
        if attempt < retries - 1:
            time.sleep(delay_s)
    err = ctypes.get_last_error()
    raise Win32Error(
        f"Failed to open Windows clipboard (Win32 error {err})",
        hint="Another application may be holding the clipboard lock; retry shortly.",
    )


def get_clipboard_text() -> str:
    """Read Unicode text from the Windows clipboard with GlobalSize bounds checking."""
    if not api.user32.IsClipboardFormatAvailable(api.CF_UNICODETEXT):
        return ""
    _open_clipboard_retry()
    try:
        handle = api.user32.GetClipboardData(api.CF_UNICODETEXT)
        if not handle:
            return ""
        size_bytes = int(api.kernel32.GlobalSize(handle))
        max_wchars = size_bytes // ctypes.sizeof(ctypes.c_wchar)
        if max_wchars <= 0:
            return ""
        ptr = api.kernel32.GlobalLock(handle)
        if not ptr:
            return ""
        try:
            raw = ctypes.wstring_at(ptr, max_wchars)
            nul = raw.find("\0")
            return raw[:nul] if nul != -1 else raw
        finally:
            api.kernel32.GlobalUnlock(handle)
    finally:
        api.user32.CloseClipboard()


def set_clipboard_text(text: str) -> None:
    """Write Unicode text to the Windows clipboard safely."""
    data = (text + "\0").encode("utf-16-le")
    hmem = api.kernel32.GlobalAlloc(api.GMEM_MOVEABLE, len(data))
    if not hmem:
        raise Win32Error("GlobalAlloc failed while writing clipboard")
    ptr = api.kernel32.GlobalLock(hmem)
    if not ptr:
        api.kernel32.GlobalFree(hmem)
        raise Win32Error("GlobalLock failed while writing clipboard")
    try:
        ctypes.memmove(ptr, data, len(data))
    finally:
        api.kernel32.GlobalUnlock(hmem)

    _open_clipboard_retry()
    try:
        api.user32.EmptyClipboard()
        if not api.user32.SetClipboardData(api.CF_UNICODETEXT, hmem):
            api.kernel32.GlobalFree(hmem)
            err = ctypes.get_last_error()
            raise Win32Error(f"SetClipboardData failed (Win32 error {err})")
    finally:
        api.user32.CloseClipboard()
