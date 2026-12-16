"""Layout-independent Win32 SendInput keyboard controller (KEYEVENTF_UNICODE + scancodes)."""

from __future__ import annotations

import ctypes
import time

from ghosthand.errors import InputError
from ghosthand.input.scancodes import KeySpec, parse_key_chord, resolve_key
from ghosthand.win32 import api
from ghosthand.win32.clipboard import get_clipboard_text, set_clipboard_text


def _dispatch_key_events(items: list[tuple[int, int, int]]) -> None:
    if not items:
        return
    arr = (api.INPUT * len(items))()
    for i, (vk, scan, flags) in enumerate(items):
        arr[i].type = api.INPUT_KEYBOARD
        arr[i]._input.ki = api.KEYBDINPUT(
            wVk=vk,
            wScan=scan,
            dwFlags=flags,
            time=0,
            dwExtraInfo=api.GHOSTHAND_INPUT_TAG,
        )
    sent = api.user32.SendInput(len(items), arr, ctypes.sizeof(api.INPUT))
    if sent != len(items):
        err = ctypes.get_last_error()
        raise InputError(
            f"SendInput(keyboard) sent {sent}/{len(items)} events (Win32 error {err})",
            hint="Target window may have higher integrity level (UIPI).",
        )


def _utf16_units(text: str) -> list[int]:
    """Encode Python str into UTF-16 code units (handling surrogate pairs cleanly)."""
    raw = text.encode("utf-16-le")
    units: list[int] = []
    for i in range(0, len(raw), 2):
        units.append(int.from_bytes(raw[i : i + 2], "little"))
    return units


class KeyboardController:
    """Win32 SendInput keyboard engine supporting Unicode typing, scancode chords, and paste."""

    def type_text(
        self,
        text: str,
        *,
        use_clipboard_above: int | None = None,
        press_enter: bool = False,
        char_delay_ms: int = 0,
    ) -> str:
        if not text:
            if press_enter:
                self.press_key("enter")
            return "sendinput.empty"

        if use_clipboard_above is not None and len(text) >= use_clipboard_above:
            method = self._paste_via_clipboard(text)
        else:
            self._type_unicode(text, char_delay_ms=char_delay_ms)
            method = "sendinput.unicode"

        if press_enter:
            time.sleep(0.02)
            self.press_key("enter")
        return method

    def _type_unicode(self, text: str, *, char_delay_ms: int = 0) -> None:
        # Handle '\n' as Enter key so multiline text works consistently across apps
        segments = text.split("\n")
        for idx, segment in enumerate(segments):
            if segment:
                units = _utf16_units(segment)
                if char_delay_ms <= 0:
                    batch: list[tuple[int, int, int]] = []
                    for code in units:
                        batch.append((0, code, api.KEYEVENTF_UNICODE))
                        batch.append((0, code, api.KEYEVENTF_UNICODE | api.KEYEVENTF_KEYUP))
                    # Send in chunks of 200 events to avoid queue saturation
                    for start in range(0, len(batch), 200):
                        _dispatch_key_events(batch[start : start + 200])
                else:
                    delay_s = char_delay_ms / 1000.0
                    for code in units:
                        _dispatch_key_events(
                            [
                                (0, code, api.KEYEVENTF_UNICODE),
                                (0, code, api.KEYEVENTF_UNICODE | api.KEYEVENTF_KEYUP),
                            ]
                        )
                        time.sleep(delay_s)
            if idx < len(segments) - 1:
                self.press_key("enter")

    def _paste_via_clipboard(self, text: str) -> str:
        previous: str | None = None
        try:
            previous = get_clipboard_text()
        except Exception:
            previous = None

        set_clipboard_text(text)
        try:
            time.sleep(0.03)
            self.press_chord("ctrl+v")
            time.sleep(0.06)
        finally:
            if previous is not None:
                try:
                    set_clipboard_text(previous)
                except Exception:
                    pass
        return "sendinput.clipboard_paste"

    def key_down(self, key: str | KeySpec) -> None:
        spec = key if isinstance(key, KeySpec) else resolve_key(key)
        flags = api.KEYEVENTF_SCANCODE if spec.scancode else 0
        if spec.extended:
            flags |= api.KEYEVENTF_EXTENDEDKEY
        _dispatch_key_events([(spec.vk, spec.scancode, flags)])

    def key_up(self, key: str | KeySpec) -> None:
        spec = key if isinstance(key, KeySpec) else resolve_key(key)
        flags = (api.KEYEVENTF_SCANCODE if spec.scancode else 0) | api.KEYEVENTF_KEYUP
        if spec.extended:
            flags |= api.KEYEVENTF_EXTENDEDKEY
        _dispatch_key_events([(spec.vk, spec.scancode, flags)])

    def press_key(self, key: str, *, hold_ms: int = 15) -> None:
        spec = resolve_key(key)
        self.key_down(spec)
        try:
            if hold_ms > 0:
                time.sleep(hold_ms / 1000.0)
        finally:
            self.key_up(spec)

    def press_chord(self, chord: str, *, hold_ms: int = 25) -> list[str]:
        specs = parse_key_chord(chord)
        pressed: list[KeySpec] = []
        primary_err: Exception | None = None
        cleanup_err: Exception | None = None
        try:
            for spec in specs:
                self.key_down(spec)
                pressed.append(spec)
                time.sleep(0.01)
            if hold_ms > 0:
                time.sleep(hold_ms / 1000.0)
        except Exception as exc:
            primary_err = exc
            raise
        finally:
            for spec in reversed(pressed):
                try:
                    self.key_up(spec)
                    time.sleep(0.01)
                except Exception as exc:
                    if cleanup_err is None:
                        cleanup_err = exc
            if primary_err is None and cleanup_err is not None:
                raise cleanup_err
        return [s.name for s in specs]
