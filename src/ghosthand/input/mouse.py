"""Silky high-frequency Win32 SendInput mouse controller with minimum-jerk Bezier curves and smooth scroll."""

from __future__ import annotations

from collections.abc import Callable
import ctypes
import math
import time
from typing import Literal

from ghosthand.errors import InputError
from ghosthand.types import Point, Rect
from ghosthand.win32 import api
from ghosthand.win32.dpi import ensure_dpi_awareness
from ghosthand.win32.monitors import get_virtual_screen_rect
from ghosthand.win32.timing import ensure_fine_timer, sleep_until

MouseButton = Literal["left", "right", "middle", "x1", "x2"]


def physical_to_sendinput_abs(x: int, y: int, vscreen: Rect) -> tuple[int, int]:
    """Convert physical screen coordinates to 0..65535 SendInput MOUSEEVENTF_VIRTUALDESK space."""
    w = max(1, vscreen.width)
    h = max(1, vscreen.height)
    ax = round((x - vscreen.left) * 65535.0 / max(1, w - 1))
    ay = round((y - vscreen.top) * 65535.0 / max(1, h - 1))
    return max(0, min(65535, ax)), max(0, min(65535, ay))


def _minimum_jerk_ease(t: float) -> float:
    """Biologically smooth minimum-jerk trajectory easing: 10t^3 - 15t^4 + 6t^5."""
    t = max(0.0, min(1.0, t))
    t3 = t * t * t
    return t3 * (10.0 + t * (-15.0 + 6.0 * t))


def _ease_out_cubic(t: float) -> float:
    t = max(0.0, min(1.0, t))
    inv = 1.0 - t
    return 1.0 - (inv * inv * inv)


def _ease_out_quint(t: float) -> float:
    """Trackpad-style inertial deceleration."""
    t = max(0.0, min(1.0, t))
    inv = 1.0 - t
    return 1.0 - inv * inv * inv * inv * inv


_FRAME_S = 1.0 / 144.0  # time-driven motion cadence (frame-rate independent, matches high-refresh displays)


def _send_mouse_inputs(events: list[tuple[int, int, int, int]]) -> None:
    """Dispatch a batch of (dx, dy, mouseData, dwFlags) via Win32 SendInput."""
    arr = (api.INPUT * len(events))()
    for i, (dx, dy, data, flags) in enumerate(events):
        arr[i].type = api.INPUT_MOUSE
        arr[i]._input.mi = api.MOUSEINPUT(
            dx=dx,
            dy=dy,
            mouseData=data,
            dwFlags=flags,
            time=0,
            dwExtraInfo=api.GHOSTHAND_INPUT_TAG,
        )
    sent = api.user32.SendInput(len(events), arr, ctypes.sizeof(api.INPUT))
    if sent != len(events):
        err = ctypes.get_last_error()
        raise InputError(
            f"SendInput(mouse) sent {sent}/{len(events)} events (Win32 error {err})",
            hint="Target window may be elevated (UIPI) or desktop input may be blocked.",
        )


def _button_flags(button: MouseButton) -> tuple[int, int, int]:
    if button == "left":
        return api.MOUSEEVENTF_LEFTDOWN, api.MOUSEEVENTF_LEFTUP, 0
    if button == "right":
        return api.MOUSEEVENTF_RIGHTDOWN, api.MOUSEEVENTF_RIGHTUP, 0
    if button == "middle":
        return api.MOUSEEVENTF_MIDDLEDOWN, api.MOUSEEVENTF_MIDDLEUP, 0
    if button == "x1":
        return api.MOUSEEVENTF_XDOWN, api.MOUSEEVENTF_XUP, 0x0001
    if button == "x2":
        return api.MOUSEEVENTF_XDOWN, api.MOUSEEVENTF_XUP, 0x0002
    raise InputError(f"Unsupported mouse button: {button}")


class MouseController:
    """High-precision Win32 SendInput mouse controller with organic Bezier glides, smooth wheel & FX hooks."""

    def __init__(self) -> None:
        self._on_move: Callable[[int, int], None] | None = None
        self._on_click: Callable[[int, int, str], None] | None = None
        self._on_scroll: Callable[[int, int, str], None] | None = None
        self._on_motion_state: Callable[[bool], None] | None = None

    def set_visual_hooks(
        self,
        *,
        on_move: Callable[[int, int], None] | None = None,
        on_click: Callable[[int, int, str], None] | None = None,
        on_scroll: Callable[[int, int, str], None] | None = None,
        on_motion_state: Callable[[bool], None] | None = None,
    ) -> None:
        """Attach optional VisualFX & InputShield callbacks for cursor trails, ripples, scrolls, and motion state."""
        self._on_move = on_move
        self._on_click = on_click
        self._on_scroll = on_scroll
        self._on_motion_state = on_motion_state

    def get_cursor_pos(self) -> Point:
        ensure_dpi_awareness()
        pt = api.POINT()
        if not api.user32.GetCursorPos(ctypes.byref(pt)):
            return Point(x=0, y=0)
        return Point(x=int(pt.x), y=int(pt.y))

    def move_to(self, x: int, y: int, *, smooth: bool = True, duration_ms: int = 160) -> None:
        ensure_dpi_awareness()
        vscreen = get_virtual_screen_rect()
        if self._on_motion_state:
            self._on_motion_state(True)
        try:
            if not smooth or duration_ms <= 0:
                ax, ay = physical_to_sendinput_abs(x, y, vscreen)
                _send_mouse_inputs(
                    [(ax, ay, 0, api.MOUSEEVENTF_ABSOLUTE | api.MOUSEEVENTF_VIRTUALDESK | api.MOUSEEVENTF_MOVE)]
                )
                if self._on_move:
                    self._on_move(x, y)
                return

            start = self.get_cursor_pos()
            dx = x - start.x
            dy = y - start.y
            dist = math.hypot(dx, dy)
            if dist < 4:
                ax, ay = physical_to_sendinput_abs(x, y, vscreen)
                _send_mouse_inputs(
                    [(ax, ay, 0, api.MOUSEEVENTF_ABSOLUTE | api.MOUSEEVENTF_VIRTUALDESK | api.MOUSEEVENTF_MOVE)]
                )
                if self._on_move:
                    self._on_move(x, y)
                return

            # Adaptive silky duration: snappy on short moves (~90ms), fluid on long glides (~170-240ms)
            eff_ms = max(75, min(duration_ms, int(65 + dist * 0.14)))
            ensure_fine_timer()
            t_start = time.perf_counter()
            total_s = eff_ms / 1000.0

            # Compute organic subtle arc perpendicular to travel vector so even horizontal/vertical moves glide naturally
            perp_x = -dy / dist
            perp_y = dx / dist
            arc = min(46.0, dist * 0.085) * (1.0 if (start.x + start.y) % 2 == 0 else -1.0)
            cx1 = start.x + dx * 0.30 + perp_x * arc * 0.85
            cy1 = start.y + dy * 0.30 + perp_y * arc * 0.85
            cx2 = start.x + dx * 0.72 + perp_x * arc * 0.45
            cy2 = start.y + dy * 0.72 + perp_y * arc * 0.45

            move_flags = (
                api.MOUSEEVENTF_ABSOLUTE
                | api.MOUSEEVENTF_VIRTUALDESK
                | api.MOUSEEVENTF_MOVE
                | api.MOUSEEVENTF_MOVE_NOCOALESCE
            )
            # Time-driven playback: position is a pure function of elapsed time, so a late frame never
            # stretches the glide or produces uneven jumps (zero visible stutter on busy systems).
            last_px, last_py = start.x, start.y
            frame_no = 0
            while True:
                frac = (time.perf_counter() - t_start) / total_s
                done = frac >= 1.0
                s = 1.0 if done else _minimum_jerk_ease(frac)
                u = 1.0 - s
                px = round((u**3) * start.x + 3 * (u**2) * s * cx1 + 3 * u * (s**2) * cx2 + (s**3) * x)
                py = round((u**3) * start.y + 3 * (u**2) * s * cy1 + 3 * u * (s**2) * cy2 + (s**3) * y)
                if done:
                    px, py = x, y
                if px != last_px or py != last_py or done:
                    ax, ay = physical_to_sendinput_abs(px, py, vscreen)
                    _send_mouse_inputs([(ax, ay, 0, move_flags)])
                    if self._on_move:
                        self._on_move(px, py)
                    last_px, last_py = px, py
                if done:
                    break
                frame_no += 1
                sleep_until(t_start + frame_no * _FRAME_S)
        finally:
            if self._on_motion_state:
                self._on_motion_state(False)

    def click(
        self,
        x: int,
        y: int,
        *,
        button: MouseButton = "left",
        clicks: int = 1,
        smooth: bool = True,
        duration_ms: int = 160,
    ) -> None:
        self.move_to(x, y, smooth=smooth, duration_ms=duration_ms)
        down_flag, up_flag, data = _button_flags(button)
        for i in range(max(1, clicks)):
            if self._on_click:
                self._on_click(x, y, button)
            _send_mouse_inputs([(0, 0, data, down_flag), (0, 0, data, up_flag)])
            if i < clicks - 1:
                time.sleep(0.035)

    def mouse_down(self, button: MouseButton = "left") -> None:
        down_flag, _, data = _button_flags(button)
        _send_mouse_inputs([(0, 0, data, down_flag)])

    def mouse_up(self, button: MouseButton = "left") -> None:
        _, up_flag, data = _button_flags(button)
        _send_mouse_inputs([(0, 0, data, up_flag)])

    def drag(
        self,
        start_x: int,
        start_y: int,
        end_x: int,
        end_y: int,
        *,
        button: MouseButton = "left",
        duration_ms: int = 240,
    ) -> None:
        self.move_to(start_x, start_y, smooth=True, duration_ms=110)
        time.sleep(0.025)
        self.mouse_down(button)
        try:
            time.sleep(0.03)
            self.move_to(end_x, end_y, smooth=True, duration_ms=max(100, duration_ms))
            time.sleep(0.03)
        finally:
            self.mouse_up(button)

    def scroll(
        self,
        *,
        x: int | None = None,
        y: int | None = None,
        delta_y: int = 0,
        delta_x: int = 0,
        smooth: bool = True,
        duration_ms: int = 170,
    ) -> None:
        if x is not None and y is not None:
            self.move_to(x, y, smooth=smooth, duration_ms=95 if smooth else 0)
            cx, cy = x, y
        else:
            pos = self.get_cursor_pos()
            cx, cy = pos.x, pos.y

        if self._on_scroll:
            direction = (
                "up"
                if delta_y > 0
                else ("down" if delta_y < 0 else ("right" if delta_x > 0 else "left"))
            )
            self._on_scroll(cx, cy, direction)

        total_y = int(delta_y * 120)
        total_x = int(delta_x * 120)
        if not smooth or (abs(total_y) < 36 and abs(total_x) < 36) or duration_ms <= 0:
            events: list[tuple[int, int, int, int]] = []
            if total_y != 0:
                events.append((0, 0, total_y & 0xFFFFFFFF, api.MOUSEEVENTF_WHEEL))
            if total_x != 0:
                events.append((0, 0, total_x & 0xFFFFFFFF, api.MOUSEEVENTF_HWHEEL))
            if events:
                _send_mouse_inputs(events)
            return

        # Time-driven 144 Hz inertial scroll (ease-out-quint, trackpad-like glide). Sub-notch deltas are
        # accumulated and emitted as fine-grained wheel units so pages glide pixel-smooth instead of in 120-unit jumps.
        magnitude = max(abs(total_y), abs(total_x))
        notches = magnitude / 120.0
        eff_s = max(0.09, min(0.46, (duration_ms / 1000.0) * 0.55 + 0.028 * notches))
        ensure_fine_timer()
        t_start = time.perf_counter()
        sent_y = 0
        sent_x = 0
        frame_no = 0
        min_unit = 3  # smallest wheel increment emitted per frame

        while True:
            frac = (time.perf_counter() - t_start) / eff_s
            done = frac >= 1.0
            eased = 1.0 if done else _ease_out_quint(frac)
            target_y = total_y if done else round(total_y * eased)
            target_x = total_x if done else round(total_x * eased)
            dy_step = target_y - sent_y
            dx_step = target_x - sent_x

            step_events: list[tuple[int, int, int, int]] = []
            if dy_step != 0 and (done or abs(dy_step) >= min_unit):
                step_events.append((0, 0, dy_step & 0xFFFFFFFF, api.MOUSEEVENTF_WHEEL))
                sent_y = target_y
            if dx_step != 0 and (done or abs(dx_step) >= min_unit):
                step_events.append((0, 0, dx_step & 0xFFFFFFFF, api.MOUSEEVENTF_HWHEEL))
                sent_x = target_x
            if step_events:
                _send_mouse_inputs(step_events)
            if done:
                break
            frame_no += 1
            sleep_until(t_start + frame_no * _FRAME_S)
