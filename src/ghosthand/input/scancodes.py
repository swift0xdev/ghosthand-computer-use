"""Win32 virtual-key codes, hardware scancodes, extended key flags, and chord parsing."""

from __future__ import annotations

from dataclasses import dataclass

from ghosthand.errors import InputError
from ghosthand.win32 import api


@dataclass(frozen=True, slots=True)
class KeySpec:
    name: str
    vk: int
    scancode: int
    extended: bool = False


_VK_TABLE: dict[str, tuple[int, bool]] = {
    "backspace": (0x08, False),
    "bksp": (0x08, False),
    "tab": (0x09, False),
    "enter": (0x0D, False),
    "return": (0x0D, False),
    "shift": (0x10, False),
    "lshift": (0xA0, False),
    "rshift": (0xA1, False),
    "ctrl": (0x11, False),
    "control": (0x11, False),
    "lctrl": (0xA2, False),
    "rctrl": (0xA3, True),
    "alt": (0x12, False),
    "menu": (0x12, False),
    "lalt": (0xA4, False),
    "ralt": (0xA5, True),
    "pause": (0x13, False),
    "capslock": (0x14, False),
    "esc": (0x1B, False),
    "escape": (0x1B, False),
    "space": (0x20, False),
    "pageup": (0x21, True),
    "pgup": (0x21, True),
    "pagedown": (0x22, True),
    "pgdn": (0x22, True),
    "end": (0x23, True),
    "home": (0x24, True),
    "left": (0x25, True),
    "up": (0x26, True),
    "right": (0x27, True),
    "down": (0x28, True),
    "printscreen": (0x2C, True),
    "prtsc": (0x2C, True),
    "insert": (0x2D, True),
    "ins": (0x2D, True),
    "delete": (0x2E, True),
    "del": (0x2E, True),
    "win": (0x5B, True),
    "lwin": (0x5B, True),
    "super": (0x5B, True),
    "meta": (0x5B, True),
    "rwin": (0x5C, True),
    "apps": (0x5D, True),
    "numlock": (0x90, True),
    "scrolllock": (0x91, False),
    "volumemute": (0xAD, True),
    "volumedown": (0xAE, True),
    "volumeup": (0xAF, True),
    "mediaplaypause": (0xB3, True),
    "f1": (0x70, False),
    "f2": (0x71, False),
    "f3": (0x72, False),
    "f4": (0x73, False),
    "f5": (0x74, False),
    "f6": (0x75, False),
    "f7": (0x76, False),
    "f8": (0x77, False),
    "f9": (0x78, False),
    "f10": (0x79, False),
    "f11": (0x7A, False),
    "f12": (0x7B, False),
    "f13": (0x7C, False),
    "f14": (0x7D, False),
    "f15": (0x7E, False),
    "f16": (0x7F, False),
    "f17": (0x80, False),
    "f18": (0x81, False),
    "f19": (0x82, False),
    "f20": (0x83, False),
    "f21": (0x84, False),
    "f22": (0x85, False),
    "f23": (0x86, False),
    "f24": (0x87, False),
    ";": (0xBA, False),
    "semicolon": (0xBA, False),
    "=": (0xBB, False),
    "equal": (0xBB, False),
    "plus": (0xBB, False),
    ",": (0xBC, False),
    "comma": (0xBC, False),
    "-": (0xBD, False),
    "minus": (0xBD, False),
    ".": (0xBE, False),
    "period": (0xBE, False),
    "/": (0xBF, False),
    "slash": (0xBF, False),
    "`": (0xC0, False),
    "grave": (0xC0, False),
    "[": (0xDB, False),
    "\\": (0xDC, False),
    "]": (0xDD, False),
    "'": (0xDE, False),
}

# Add alphanumeric keys
for _c in "0123456789":
    _VK_TABLE[_c] = (ord(_c), False)
for _c in "abcdefghijklmnopqrstuvwxyz":
    _VK_TABLE[_c] = (ord(_c.upper()), False)


def resolve_key(name: str) -> KeySpec:
    """Resolve a human key name ('ctrl', 'enter', 'a', 'f5') to VK + hardware scancode."""
    raw = name.strip().lower()
    if not raw:
        raise InputError("Empty key name")
    if raw in _VK_TABLE:
        vk, ext = _VK_TABLE[raw]
        scan = int(api.user32.MapVirtualKeyW(vk, 0))
        return KeySpec(name=raw, vk=vk, scancode=scan, extended=ext)

    if len(raw) == 1:
        vk_scan = api.user32.VkKeyScanW(raw)
        if vk_scan != -1:
            vk = vk_scan & 0xFF
            scan = int(api.user32.MapVirtualKeyW(vk, 0))
            return KeySpec(name=raw, vk=vk, scancode=scan, extended=False)

    raise InputError(
        f"Unknown key name: '{name}'",
        hint="Use standard names like 'ctrl', 'alt', 'shift', 'win', 'enter', 'tab', 'esc', 'f1'..'f12', or single characters.",
    )


def parse_key_chord(chord: str) -> list[KeySpec]:
    """Parse a key chord string like 'ctrl+shift+p' or 'alt+tab' into KeySpecs."""
    parts = [p.strip() for p in chord.split("+") if p.strip()]
    if not parts:
        raise InputError(f"Empty key chord: '{chord}'")
    return [resolve_key(p) for p in parts]
