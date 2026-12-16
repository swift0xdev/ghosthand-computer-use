"""Spatial Cursor Choreography: resolves on-screen UI elements & carets linked to keyboard shortcuts and typing."""

from __future__ import annotations

import ctypes
from dataclasses import dataclass

from ghosthand.state.store import StateStore
from ghosthand.types import Point, Rect, UIElement, UIStateSnapshot, WindowInfo
from ghosthand.win32 import api
from ghosthand.win32.windows import get_foreground_window_info


@dataclass(frozen=True, slots=True)
class SpatialTarget:
    point: Point
    bounds: Rect | None
    label: str
    source: str


# Normalized shortcut -> (name_substrings, preferred_control_types, friendly_label)
_SHORTCUT_SPECS: dict[str, tuple[tuple[str, ...], tuple[str, ...], str]] = {
    "ctrl+t": (("new tab", "add tab", "open a new tab"), ("Button", "TabItem"), "New Tab"),
    "ctrl+l": (("address and search bar", "address bar", "search or enter", "address"), ("Edit", "ComboBox"), "Address Bar"),
    "alt+d": (("address and search bar", "address bar", "address"), ("Edit", "ComboBox"), "Address Bar"),
    "f6": (("address and search bar", "address bar", "address"), ("Edit", "ComboBox"), "Address Bar"),
    "ctrl+w": (("close tab", "close"), ("Button",), "Close Tab"),
    "ctrl+r": (("reload", "refresh"), ("Button",), "Reload"),
    "f5": (("reload", "refresh"), ("Button",), "Refresh"),
    "alt+left": (("back",), ("Button",), "Back"),
    "alt+right": (("forward",), ("Button",), "Forward"),
    "ctrl+f": (("find", "search"), ("Edit", "ComboBox", "Button"), "Find"),
    "/": (("quick search", "search", "find"), ("Button", "Edit", "ComboBox"), "Quick Search"),
    "ctrl+k": (("command palette", "quick open", "search"), ("Button", "Edit", "ComboBox"), "Command Palette"),
    "ctrl+s": (("save",), ("Button", "MenuItem"), "Save"),
    "ctrl+p": (("print",), ("Button", "MenuItem"), "Print"),
    "ctrl+n": (("new window", "new file", "new"), ("Button", "MenuItem"), "New"),
}

_BROWSER_PROCESSES = frozenset({"chrome.exe", "brave.exe", "msedge.exe", "firefox.exe", "opera.exe", "vivaldi.exe", "arc.exe"})

_KEY_SYMBOLS: dict[str, str] = {
    "ctrl": "CTRL",
    "control": "CTRL",
    "alt": "ALT",
    "shift": "SHIFT",
    "win": "WIN",
    "enter": "ENTER",
    "return": "ENTER",
    "tab": "TAB",
    "esc": "ESC",
    "escape": "ESC",
    "space": "SPACE",
    "backspace": "BKSP",
    "delete": "DEL",
    "left": "←",
    "right": "→",
    "up": "↑",
    "down": "↓",
    "pageup": "PGUP",
    "pagedown": "PGDN",
    "home": "HOME",
    "end": "END",
}


def normalize_shortcut(keys: str) -> str:
    parts = [p.strip().lower() for p in keys.split("+") if p.strip()]
    if not parts:
        return ""
    alias = {"control": "ctrl", "return": "enter", "escape": "esc"}
    norm = [alias.get(p, p) for p in parts]
    # Canonical modifier ordering
    mods = [m for m in ("ctrl", "alt", "shift", "win") if m in norm[:-1]]
    rest = [p for p in norm[:-1] if p not in ("ctrl", "alt", "shift", "win")]
    return "+".join([*mods, *rest, norm[-1]])


def format_keycap_label(keys: str) -> str:
    """Render a clean human-readable keycap string (e.g. 'ctrl+t' -> 'CTRL + T')."""
    parts = [p.strip() for p in keys.split("+") if p.strip()]
    if not parts:
        return keys.strip().upper()[:16]
    rendered = [_KEY_SYMBOLS.get(p.lower(), p.upper()) for p in parts]
    return " + ".join(rendered)[:24]


def _is_reasonable_control_rect(rect: Rect, fg_bounds: Rect | None) -> bool:
    if rect.is_empty() or rect.width < 2 or rect.height < 2:
        return False
    if fg_bounds is not None and not fg_bounds.is_empty():
        if rect.width > fg_bounds.width * 0.90 and rect.height > fg_bounds.height * 0.85:
            return False
    return True


def _query_win32_caret_or_focus(fg: WindowInfo | None) -> SpatialTarget | None:
    """Fast (<1ms) Win32 GetGUIThreadInfo query for the live text caret or focused child control."""
    fg_hwnd = fg.hwnd if fg is not None else int(api.user32.GetForegroundWindow() or 0)
    if not fg_hwnd:
        return None
    fg_bounds = fg.bounds if fg is not None else None
    tid = int(api.user32.GetWindowThreadProcessId(fg_hwnd, None) or 0)
    if not tid:
        return None
    gui = api.GUITHREADINFO()
    gui.cbSize = ctypes.sizeof(api.GUITHREADINFO)
    if not api.user32.GetGUIThreadInfo(tid, ctypes.byref(gui)):
        return None

    # 1. Exact hardware text caret rectangle mapped to screen space
    if gui.hwndCaret:
        rc = gui.rcCaret
        cw = int(rc.right - rc.left)
        ch = int(rc.bottom - rc.top)
        if ch > 0 or cw > 0:
            pt1 = api.POINT(int(rc.left), int(rc.top))
            pt2 = api.POINT(int(rc.right), int(rc.bottom))
            if api.user32.ClientToScreen(gui.hwndCaret, ctypes.byref(pt1)) and api.user32.ClientToScreen(
                gui.hwndCaret, ctypes.byref(pt2)
            ):
                caret_rect = Rect(
                    left=min(pt1.x, pt2.x),
                    top=min(pt1.y, pt2.y),
                    right=max(pt1.x + 2, pt2.x),
                    bottom=max(pt1.y + 14, pt2.y),
                )
                return SpatialTarget(
                    point=Point(x=caret_rect.center_x, y=caret_rect.center_y),
                    bounds=caret_rect,
                    label="Active Caret",
                    source="win32.caret",
                )

    # 2. Focused child HWND bounding rect (if it is a real child control, not the whole root window)
    if gui.hwndFocus and int(gui.hwndFocus) != fg_hwnd:
        wrc = api.RECT()
        if api.user32.GetWindowRect(gui.hwndFocus, ctypes.byref(wrc)):
            frect = Rect(left=int(wrc.left), top=int(wrc.top), right=int(wrc.right), bottom=int(wrc.bottom))
            if _is_reasonable_control_rect(frect, fg_bounds):
                return SpatialTarget(
                    point=Point(x=frect.center_x, y=frect.center_y),
                    bounds=frect,
                    label="Focused Control",
                    source="win32.focus_hwnd",
                )
    return None


def _match_element_in_snapshot(
    snap: UIStateSnapshot | None,
    *,
    keywords: tuple[str, ...],
    control_types: tuple[str, ...],
    fg: WindowInfo | None,
) -> UIElement | None:
    if snap is None or not snap.elements:
        return None
    if fg is not None and snap.foreground_window is not None and snap.foreground_window.hwnd != fg.hwnd:
        return None

    fg_bounds = fg.bounds if fg is not None else snap.reference_bounds
    best: tuple[int, UIElement] | None = None
    for el in snap.elements:
        if el.is_offscreen or not _is_reasonable_control_rect(el.bounds, fg_bounds):
            continue
        low_name = el.name.lower()
        if not low_name:
            continue
        score = 0
        for idx, kw in enumerate(keywords):
            if low_name == kw:
                score = max(score, 100 - idx * 5)
            elif kw in low_name:
                score = max(score, 75 - idx * 5)
        if score == 0:
            continue
        if el.control_type in control_types:
            score += 25
        if el.is_enabled:
            score += 5
        # For "Close" button on Ctrl+W, prefer tab-strip close over top-right window close
        if keywords == ("close tab", "close") and fg_bounds and el.bounds.right > fg_bounds.right - 65:
            score -= 40
        if best is None or score > best[0]:
            best = (score, el)
    return best[1] if best is not None else None


def _focused_element_in_snapshot(snap: UIStateSnapshot | None, fg: WindowInfo | None) -> UIElement | None:
    if snap is None or not snap.elements:
        return None
    if fg is not None and snap.foreground_window is not None and snap.foreground_window.hwnd != fg.hwnd:
        return None
    fg_bounds = fg.bounds if fg is not None else snap.reference_bounds
    candidates = [
        el
        for el in snap.elements
        if el.is_focused and not el.is_offscreen and _is_reasonable_control_rect(el.bounds, fg_bounds)
    ]
    if not candidates:
        return None
    # Prefer deepest leaf control (smallest area)
    candidates.sort(key=lambda e: e.bounds.area)
    return candidates[0]


def _browser_geometry_fallback(shortcut: str, fg: WindowInfo | None) -> SpatialTarget | None:
    """Fast heuristic browser UI chrome positions when no UIA snapshot is cached yet."""
    if fg is None or fg.bounds.is_empty():
        return None
    if fg.process_name.lower() not in _BROWSER_PROCESSES:
        return None
    scale = max(1.0, min(2.5, float(fg.dpi or 96) / 96.0))
    b = fg.bounds
    if shortcut in ("ctrl+l", "alt+d", "f6"):
        y = min(b.bottom - 10, b.top + round(54 * scale))
        r = Rect(left=b.left + round(140 * scale), top=y - round(14 * scale), right=b.right - round(220 * scale), bottom=y + round(14 * scale))
        return SpatialTarget(point=Point(x=r.center_x, y=r.center_y), bounds=r, label="Address Bar", source="browser.geometry")
    if shortcut == "ctrl+t":
        y = min(b.bottom - 10, b.top + round(20 * scale))
        x = min(b.right - round(160 * scale), b.left + round(b.width * 0.45))
        r = Rect(left=x - round(16 * scale), top=y - round(12 * scale), right=x + round(16 * scale), bottom=y + round(12 * scale))
        return SpatialTarget(point=Point(x=x, y=y), bounds=r, label="New Tab", source="browser.geometry")
    if shortcut in ("ctrl+r", "f5"):
        y = min(b.bottom - 10, b.top + round(54 * scale))
        x = min(b.right - 20, b.left + round(96 * scale))
        r = Rect(left=x - round(14 * scale), top=y - round(14 * scale), right=x + round(14 * scale), bottom=y + round(14 * scale))
        return SpatialTarget(point=Point(x=x, y=y), bounds=r, label="Reload", source="browser.geometry")
    if shortcut == "ctrl+f":
        y = min(b.bottom - 10, b.top + round(94 * scale))
        x = max(b.left + 40, b.right - round(210 * scale))
        r = Rect(left=x - round(110 * scale), top=y - round(16 * scale), right=x + round(110 * scale), bottom=y + round(16 * scale))
        return SpatialTarget(point=Point(x=x, y=y), bounds=r, label="Find Bar", source="browser.geometry")
    return None


class ShortcutTargetResolver:
    """Resolves exact screen targets linked to keyboard shortcuts and active text carets in <2ms."""

    def __init__(self, store: StateStore) -> None:
        self._store = store

    def resolve_shortcut(self, keys: str, *, fg: WindowInfo | None = None) -> SpatialTarget | None:
        """Locate the UI element or focused caret linked to a keyboard key or shortcut chord."""
        norm = normalize_shortcut(keys)
        if not norm:
            return None
        active_fg = fg or get_foreground_window_info()
        snap = self._store.latest()

        # 1. Semantic shortcut -> cached UIA element in active window
        spec = _SHORTCUT_SPECS.get(norm)
        if spec is not None:
            keywords, ctypes_pref, friendly = spec
            matched = _match_element_in_snapshot(snap, keywords=keywords, control_types=ctypes_pref, fg=active_fg)
            if matched is not None:
                return SpatialTarget(
                    point=matched.center,
                    bounds=matched.bounds,
                    label=matched.name[:24] or friendly,
                    source="uia.shortcut_map",
                )
            geom = _browser_geometry_fallback(norm, active_fg)
            if geom is not None:
                return geom

        # 2. Focused element / live caret (ideal for Enter, Space, Tab, Escape, Arrow keys, Ctrl+A/C/V)
        return self.resolve_caret_or_focus(fg=active_fg)

    def resolve_caret_or_focus(self, *, fg: WindowInfo | None = None) -> SpatialTarget | None:
        """Locate the currently focused input control or live Win32 text caret for typing choreography."""
        active_fg = fg or get_foreground_window_info()
        snap = self._store.latest()

        caret = _query_win32_caret_or_focus(active_fg)
        if caret is not None:
            return caret

        focused_el = _focused_element_in_snapshot(snap, active_fg)
        if focused_el is not None:
            return SpatialTarget(
                point=focused_el.center,
                bounds=focused_el.bounds,
                label=focused_el.name[:24] or focused_el.control_type,
                source="uia.focused_element",
            )
        return None
