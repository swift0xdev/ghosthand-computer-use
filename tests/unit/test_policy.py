"""Unit tests for PolicyEngine, InputLock, and KillSwitch."""

from __future__ import annotations

import pytest

from ghosthand.config import PolicyConfig
from ghosthand.errors import KillSwitchActiveError, PolicyBlockedError
from ghosthand.policy import InputLock, KillSwitch, PolicyEngine
from ghosthand.types import Point, Rect, WindowInfo


def _win(hwnd: int = 1, title: str = "Notepad", proc: str = "notepad.exe") -> WindowInfo:
    return WindowInfo(
        hwnd=hwnd,
        pid=1234,
        tid=5678,
        title=title,
        class_name="Notepad",
        process_name=proc,
        executable_path=f"C:\\Windows\\{proc}",
        bounds=Rect(left=0, top=0, right=800, bottom=600),
        is_visible=True,
        is_minimized=False,
        is_maximized=False,
        is_foreground=True,
        is_cloaked=False,
        z_order=0,
    )


def test_policy_blocks_sensitive_process_and_title() -> None:
    engine = PolicyEngine(PolicyConfig())
    engine.check_window(_win(title="Notes", proc="notepad.exe"), action="click")

    with pytest.raises(PolicyBlockedError):
        engine.check_window(_win(title="Vault", proc="1Password.exe"), action="type")

    with pytest.raises(PolicyBlockedError):
        engine.check_window(_win(title="User Account Control", proc="consent.exe"), action="click")


def test_policy_scoping_and_shortcuts() -> None:
    engine = PolicyEngine(
        PolicyConfig(
            allowed_processes=["code.exe"],
            allowed_region=(0, 0, 1000, 800),
        )
    )
    engine.check_window(_win(title="VS Code", proc="Code.exe"), action="click")
    with pytest.raises(PolicyBlockedError):
        engine.check_window(_win(title="PowerShell", proc="pwsh.exe"), action="click")

    engine.check_point(Point(x=500, y=400), action="click")
    with pytest.raises(PolicyBlockedError):
        engine.check_point(Point(x=1200, y=400), action="click")

    with pytest.raises(PolicyBlockedError):
        engine.check_shortcut("Alt+F4")
    engine.check_shortcut("Ctrl+Shift+P")


def test_killswitch_and_input_lock() -> None:
    ks = KillSwitch()
    ks.assert_clear()
    ks.trip("manual test")
    with pytest.raises(KillSwitchActiveError):
        ks.assert_clear()
    ks.reset()
    ks.assert_clear()

    lock = InputLock()
    with lock.acquire("test"):
        assert lock.current_holder == "test"
    assert lock.current_holder is None
