"""Unit tests for Win32 scancodes, key-chord parsing, UTF-16 encoding, and SendInput mouse mapping."""

from __future__ import annotations

import pytest

from ghosthand.errors import InputError
from ghosthand.input.keyboard import _utf16_units
from ghosthand.input.mouse import physical_to_sendinput_abs
from ghosthand.input.scancodes import parse_key_chord, resolve_key
from ghosthand.types import Rect


def test_resolve_key_and_chords() -> None:
    specs = parse_key_chord("ctrl+shift+p")
    assert [s.name for s in specs] == ["ctrl", "shift", "p"]
    assert specs[0].vk == 0x11
    assert specs[1].vk == 0x10
    assert specs[2].vk == ord("P")
    assert all(s.scancode > 0 for s in specs)

    arrow = resolve_key("right")
    assert arrow.extended is True

    with pytest.raises(InputError):
        resolve_key("nonexistent_key_xyz")


def test_utf16_units_handles_arabic_french_and_emoji() -> None:
    units = _utf16_units("سلام café 🚀")
    # Emoji 🚀 is U+1F680 -> 2 UTF-16 surrogate code units
    assert len(units) == len("سلام café ") + 2


def test_physical_to_sendinput_abs_virtual_desktop() -> None:
    vscreen = Rect(left=-1920, top=0, right=1920, bottom=1080)
    assert physical_to_sendinput_abs(-1920, 0, vscreen) == (0, 0)
    assert physical_to_sendinput_abs(1919, 1079, vscreen) == (65535, 65535)
    mid = physical_to_sendinput_abs(0, 540, vscreen)
    assert 32700 <= mid[0] <= 32850
    assert 32700 <= mid[1] <= 32850
