"""Unit tests for BackgroundController LPARAM packing and Win32 error guards."""

from __future__ import annotations

import pytest

from ghosthand.background import BackgroundController, pack_key_lparam, pack_lparam_xy
from ghosthand.errors import Win32Error


def test_pack_lparam_xy_and_key_lparam() -> None:
    lp = pack_lparam_xy(320, 240)
    assert (lp & 0xFFFF) == 320
    assert ((lp >> 16) & 0xFFFF) == 240

    neg = pack_lparam_xy(-10, -20)
    assert (neg & 0xFFFF) == (0x10000 - 10)
    assert ((neg >> 16) & 0xFFFF) == (0x10000 - 20)

    klp_down = pack_key_lparam(0x1E, extended=False, key_up=False)
    assert (klp_down & 0xFFFF) == 1
    assert ((klp_down >> 16) & 0xFF) == 0x1E
    assert not (klp_down & (1 << 31))

    klp_up = pack_key_lparam(0x4D, extended=True, key_up=True)
    assert klp_up & (1 << 24)
    assert klp_up & (1 << 30)
    assert klp_up & (1 << 31)


def test_background_controller_rejects_invalid_hwnd() -> None:
    bg = BackgroundController()
    with pytest.raises(Win32Error):
        bg.click(0, 10, 10)
    with pytest.raises(Win32Error):
        bg.type_text(0, "hello")
