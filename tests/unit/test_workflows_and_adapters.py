"""Unit tests for UIA app-family adapters, declarative WorkflowEngine, and Starlette dashboard."""

from __future__ import annotations

from pathlib import Path

from starlette.testclient import TestClient

from ghosthand.config import GhostHandConfig
from ghosthand.dashboard import create_dashboard_app
from ghosthand.mcp.tools import GhostHandRuntime
from ghosthand.types import Point, Rect, UIElement, UIStateSnapshot, WindowInfo
from ghosthand.uia.adapters import detect_app_family
from ghosthand.workflows import WorkflowEngine, WorkflowStep


def _window(proc: str, cls: str) -> WindowInfo:
    return WindowInfo(
        hwnd=10,
        pid=20,
        tid=30,
        title="Test",
        class_name=cls,
        process_name=proc,
        executable_path=proc,
        bounds=Rect(left=0, top=0, right=800, bottom=600),
        is_visible=True,
        is_minimized=False,
        is_maximized=False,
        is_foreground=True,
        is_cloaked=False,
        z_order=0,
    )


def test_detect_app_family() -> None:
    assert detect_app_family(_window("chrome.exe", "Chrome_WidgetWin_1")).family == "chromium"
    assert detect_app_family(_window("Code.exe", "Chrome_WidgetWin_1")).family == "electron"
    assert detect_app_family(_window("explorer.exe", "CabinetWClass")).family == "explorer"
    assert detect_app_family(_window("notepad.exe", "Notepad")).family == "win32"


def test_workflow_engine_dry_run_with_mocked_observer(tmp_path: Path) -> None:
    cfg = GhostHandConfig()
    cfg.policy.dry_run = True
    cfg.session.directory = tmp_path
    rt = GhostHandRuntime.create(cfg)
    try:
        fake_elem = UIElement(
            element_id="e1",
            som_id=1,
            name="Deploy",
            control_type="Button",
            bounds=Rect(left=50, top=50, right=150, bottom=90),
            center=Point(x=100, y=70),
            is_interactive=True,
        )
        fake_snap = UIStateSnapshot(
            state_id="st_0001",
            timestamp_ms=1000,
            reference_bounds=Rect(left=0, top=0, right=1920, bottom=1080),
            elements=(fake_elem,),
        )
        rt.observer.observe = lambda **_: rt.store.record(fake_snap)  # type: ignore[method-assign]

        wf = WorkflowEngine(rt)
        res = wf.run(
            [
                WorkflowStep(action="observe"),
                WorkflowStep(action="assert_element", query="Deploy"),
                WorkflowStep(action="click", query="Deploy"),
                WorkflowStep(action="press_keys", keys="ctrl+s"),
            ]
        )
        assert res.ok is True
        assert res.completed_steps == 4
        assert res.last_state_id == "st_0001"
    finally:
        rt.stop_background()


def test_dashboard_api_endpoints(tmp_path: Path) -> None:
    cfg = GhostHandConfig()
    cfg.session.directory = tmp_path
    rt = GhostHandRuntime.create(cfg)
    try:
        app = create_dashboard_app(rt)
        client = TestClient(app)

        home = client.get("/")
        assert home.status_code == 200
        assert "GhostHand Studio" in home.text

        st = client.get("/api/status").json()
        assert st["ok"] is True
        assert st["killswitch_tripped"] is False

        rt.killswitch.trip("unit test")
        assert client.get("/api/status").json()["killswitch_tripped"] is True
        reset = client.post("/api/killswitch/reset").json()
        assert reset["killswitch_tripped"] is False
    finally:
        rt.stop_background()
