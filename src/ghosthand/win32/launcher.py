"""Safe Windows application launcher and DPI/work-area aware window snap tiling."""

from __future__ import annotations

import os
import subprocess
import time
from typing import Literal

from ghosthand.config import PolicyConfig
from ghosthand.errors import Win32Error
from ghosthand.policy.rules import PolicyEngine
from ghosthand.types import Rect, WindowInfo
from ghosthand.win32.monitors import enumerate_monitors, get_primary_monitor
from ghosthand.win32.windows import (
    enumerate_windows,
    focus_window,
    get_window_info,
    maximize_window,
    move_resize_window,
    restore_window,
)

SnapPosition = Literal[
    "left_half",
    "right_half",
    "top_half",
    "bottom_half",
    "top_left",
    "top_right",
    "bottom_left",
    "bottom_right",
    "center",
    "maximize",
]


def compute_snap_rect(work_area: Rect, position: SnapPosition) -> Rect:
    """Compute exact monitor work-area coordinates for window snap/tile layouts."""
    left, top, right, bottom = work_area.left, work_area.top, work_area.right, work_area.bottom
    w = max(200, work_area.width)
    h = max(200, work_area.height)
    hw = w // 2
    hh = h // 2

    if position == "left_half":
        return Rect(left=left, top=top, right=left + hw, bottom=bottom)
    if position == "right_half":
        return Rect(left=left + hw, top=top, right=right, bottom=bottom)
    if position == "top_half":
        return Rect(left=left, top=top, right=right, bottom=top + hh)
    if position == "bottom_half":
        return Rect(left=left, top=top + hh, right=right, bottom=bottom)
    if position == "top_left":
        return Rect(left=left, top=top, right=left + hw, bottom=top + hh)
    if position == "top_right":
        return Rect(left=left + hw, top=top, right=right, bottom=top + hh)
    if position == "bottom_left":
        return Rect(left=left, top=top + hh, right=left + hw, bottom=bottom)
    if position == "bottom_right":
        return Rect(left=left + hw, top=top + hh, right=right, bottom=bottom)
    if position == "center":
        cw = round(w * 0.72)
        ch = round(h * 0.78)
        cx = left + (w - cw) // 2
        cy = top + (h - ch) // 2
        return Rect(left=cx, top=cy, right=cx + cw, bottom=cy + ch)
    return work_area


def snap_window(
    hwnd: int,
    position: SnapPosition,
    *,
    monitor_index: int | None = None,
) -> Rect:
    """Snap a window cleanly to a monitor work-area tile without overlapping the taskbar."""
    info = get_window_info(hwnd)
    if info is None:
        raise Win32Error(f"Window handle {hwnd} is not valid")

    monitors = enumerate_monitors()
    target_mon = None
    if monitor_index is not None:
        target_mon = next((m for m in monitors if m.index == monitor_index), None)
    elif info.monitor_index is not None:
        target_mon = next((m for m in monitors if m.index == info.monitor_index), None)
    if target_mon is None:
        target_mon = get_primary_monitor()
    if target_mon is None:
        raise Win32Error("No monitors available for window snapping")

    if position == "maximize":
        restore_window(hwnd)
        maximize_window(hwnd)
        return target_mon.work_area

    rect = compute_snap_rect(target_mon.work_area, position)
    if info.is_minimized or info.is_maximized:
        restore_window(hwnd)
        time.sleep(0.03)
    move_resize_window(hwnd, x=rect.left, y=rect.top, width=rect.width, height=rect.height)
    return rect


def launch_app(
    target: str,
    *,
    args: list[str] | None = None,
    wait_for_window: bool = True,
    wait_timeout_ms: int = 4000,
    dry_run: bool = False,
    policy: PolicyEngine | None = None,
) -> tuple[int | None, WindowInfo | None]:
    """Launch a Windows app, file, or URI safely under PolicyEngine guards and wait for its HWND."""
    cleaned = target.strip()
    if not cleaned:
        raise Win32Error("Empty launch target")
    active_policy = policy or PolicyEngine(PolicyConfig())
    active_policy.check_launch_target(cleaned)

    if dry_run:
        return None, None

    before_hwnds = {w.hwnd for w in enumerate_windows()}
    pid: int | None = None
    low = cleaned.lower()

    if low.startswith(("http://", "https://", "ms-settings:")):
        os.startfile(cleaned)
    else:
        safe_args = [str(a) for a in (args or [])]
        proc = subprocess.Popen([cleaned, *safe_args], shell=False)
        pid = proc.pid

    if not wait_for_window:
        return pid, None

    deadline = time.perf_counter() + (wait_timeout_ms / 1000.0)
    while time.perf_counter() < deadline:
        current = enumerate_windows()
        if pid is not None:
            by_pid = [w for w in current if w.pid == pid]
            if by_pid:
                focus_window(by_pid[0].hwnd)
                return pid, by_pid[0]
        new_wins = [w for w in current if w.hwnd not in before_hwnds]
        if new_wins:
            focus_window(new_wins[0].hwnd)
            return pid, new_wins[0]
        time.sleep(0.1)

    return pid, None
