"""Automated 44-tool contract invariant & chaos resilience suite across all 6 Windows UI engine families."""

from __future__ import annotations

import ast
import json
from pathlib import Path
import time
from typing import Any
from unittest.mock import MagicMock, patch

from ghosthand.config import GhostHandConfig
from ghosthand.mcp.server import build_mcp_server
from ghosthand.types import Point, Rect, UIElement, UIStateSnapshot, WindowInfo
from ghosthand.uia.adapters import detect_app_family
from ghosthand.uia.patterns import _locate_element
from ghosthand.workflows.engine import WorkflowEngine, WorkflowStep


def _win(
    *,
    hwnd: int = 9001,
    proc: str = "app.exe",
    cls: str = "WindowClass",
    title: str = "App",
    exe: str = "",
) -> WindowInfo:
    b = Rect(left=0, top=0, right=1920, bottom=1080)
    return WindowInfo(
        hwnd=hwnd,
        pid=1234,
        tid=1,
        title=title,
        class_name=cls,
        process_name=proc,
        executable_path=exe or f"C:\\{proc}",
        bounds=b,
        client_bounds=b,
        is_visible=True,
        is_minimized=False,
        is_maximized=True,
        is_foreground=True,
        is_cloaked=False,
        z_order=0,
        dpi=144,
    )


def test_ast_contract_every_action_result_tool_reports_full_telemetry() -> None:
    """Static contract gate: EVERY MCP tool returning ActionResult must report t0, elapsed_ms, verified_change & events_observed."""
    tools_path = Path(__file__).resolve().parents[2] / "src" / "ghosthand" / "mcp" / "tools.py"
    src = tools_path.read_text(encoding="utf-8")
    tree = ast.parse(src)
    reg = next(
        n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "register_tools"
    )

    violations: list[str] = []
    checked = 0
    for node in reg.body:
        if not isinstance(node, ast.FunctionDef):
            continue
        seg = ast.get_source_segment(src, node) or ""
        if "ActionResult(" not in seg:
            continue
        checked += 1
        for required in ("t0 = time.perf_counter()", "elapsed_ms=", "verified_change=", "events_observed="):
            if required not in seg:
                violations.append(f"{node.name}: missing {required}")

    assert checked >= 15
    assert not violations, f"Telemetry contract violations: {violations}"


def test_uia_locate_element_ignores_comtypes_null_pointers_and_falls_through() -> None:
    """In comtypes, NULL POINTER(IUIAutomationElement) has `ptr is not None` == True but `bool(ptr)` == False."""

    class _NullComPtr:
        def __bool__(self) -> bool:
            return False

    real_el = object()
    root = MagicMock()
    # runtime_id & automation_id return COM NULL pointers; name returns real element
    root.FindFirst.side_effect = [_NullComPtr(), _NullComPtr(), real_el]
    uia = MagicMock()
    uia.ElementFromHandle.return_value = root
    uia_mod = MagicMock()
    uia_mod.TreeScope_Subtree = 7

    elem = UIElement(
        element_id="e1",
        som_id=1,
        name="Save",
        control_type="Button",
        automation_id="btnSave",
        bounds=Rect(left=10, top=10, right=100, bottom=40),
        center=Point(x=55, y=25),
        hwnd=9001,
        runtime_id=(42, 99),
    )

    with patch("ghosthand.uia.patterns.api.user32.IsWindow", return_value=1):
        found = _locate_element(uia, uia_mod, elem)
    assert found is real_el
    assert root.FindFirst.call_count == 3


def test_minimized_void_coordinates_rejected_across_click_hover_drag_scroll() -> None:
    cfg = GhostHandConfig(profile="full")
    mcp, rt = build_mcp_server(cfg, manage_background=False)
    win = _win(proc="brave.exe", title="Brave")
    min_el = UIElement(
        element_id="e1",
        som_id=1,
        name="Minimized Button",
        control_type="Button",
        bounds=Rect(left=-32000, top=-32000, right=-31900, bottom=-31960),
        center=Point(x=-31950, y=-31980),
        hwnd=9001,
    )
    snap = UIStateSnapshot(
        state_id="st_0001",
        timestamp_ms=int(time.time() * 1000),
        scope_hwnd=9001,
        reference_bounds=win.bounds,
        foreground_window=win,
        elements=(min_el,),
    )
    rt.store.record(snap)

    with (
        patch("ghosthand.mcp.tools.get_foreground_window_info", return_value=win),
        patch("ghosthand.mcp.tools.get_window_info", return_value=win),
        patch.object(rt.visual_fx, "begin_activity", return_value=False),
        patch.object(rt.visual_fx, "end_activity"),
    ):
        for tool_name, kwargs in (
            ("click", {"element_id": "e1", "state_id": "st_0001"}),
            ("hover", {"element_id": "e1", "state_id": "st_0001"}),
            ("scroll", {"element_id": "e1", "state_id": "st_0001"}),
            ("drag", {"start_x": -32000, "start_y": -32000, "end_x": 500, "end_y": 500, "coord_space": "physical"}),
        ):
            out = json.loads(mcp._tool_manager._tools[tool_name].fn(**kwargs))
            assert out["ok"] is False, f"{tool_name} must reject minimized void coords"
            assert out["error"] == "window_minimized"


def test_click_click_text_and_workflow_never_invoke_text_inputs() -> None:
    cfg = GhostHandConfig(profile="full")
    cfg.input.verify_after_action = False
    mcp, rt = build_mcp_server(cfg, manage_background=False)
    win = _win(proc="brave.exe", title="Search - Brave")
    edit_el = UIElement(
        element_id="e5",
        som_id=5,
        name="Search box",
        control_type="ComboBox",
        bounds=Rect(left=400, top=100, right=900, bottom=140),
        center=Point(x=650, y=120),
        patterns=("Invoke", "Value"),
        hwnd=9001,
    )
    snap = UIStateSnapshot(
        state_id="st_0001",
        timestamp_ms=int(time.time() * 1000),
        scope_hwnd=9001,
        reference_bounds=win.bounds,
        foreground_window=win,
        elements=(edit_el,),
    )
    rt.store.record(snap)

    with (
        patch("ghosthand.mcp.tools.get_foreground_window_info", return_value=win),
        patch("ghosthand.mcp.tools.get_window_info", return_value=win),
        patch("ghosthand.workflows.engine.get_window_info", return_value=win),
        patch("ghosthand.mcp.tools.execute_element_pattern") as mock_pat_tools,
        patch("ghosthand.workflows.engine.execute_element_pattern") as mock_pat_wf,
        patch.object(rt.observer, "observe", return_value=snap),
        patch.object(rt.mouse, "click") as mock_click,
        patch.object(rt.visual_fx, "begin_activity", return_value=False),
        patch.object(rt.visual_fx, "end_activity"),
    ):
        r1 = json.loads(mcp._tool_manager._tools["click"].fn(element_id="e5", state_id="st_0001"))
        r2 = json.loads(mcp._tool_manager._tools["click_text"].fn(text="Search box"))
        wf = WorkflowEngine(rt).run([WorkflowStep(action="click", query="Search box")])

        assert r1["ok"] is True and r2["ok"] is True and wf.ok is True
        mock_pat_tools.assert_not_called()
        mock_pat_wf.assert_not_called()
        assert mock_click.call_count == 3


def test_six_windows_ui_engine_families_classified_accurately() -> None:
    cases: list[tuple[dict[str, Any], str]] = [
        ({"proc": "brave.exe", "cls": "Chrome_WidgetWin_1"}, "chromium"),
        ({"proc": "arc.exe", "cls": "Chrome_WidgetWin_1"}, "chromium"),
        ({"proc": "code.exe", "cls": "Chrome_WidgetWin_1"}, "electron"),
        ({"proc": "notion.exe", "cls": "Chrome_WidgetWin_1"}, "electron"),
        ({"proc": "ApplicationFrameHost.exe", "cls": "ApplicationFrameWindow"}, "winui3"),
        ({"proc": "Notepad.exe", "cls": "Notepad", "exe": r"C:\Program Files\WindowsApps\Microsoft.WindowsNotepad_11\Notepad.exe"}, "winui3"),
        ({"proc": "mspaint.exe", "cls": "MSPaintApp", "exe": r"C:\Program Files\WindowsApps\Microsoft.Paint_11\mspaint.exe"}, "winui3"),
        ({"proc": "devenv.exe", "cls": "HwndWrapper[DefaultDomain;;1234]"}, "wpf"),
        ({"proc": "explorer.exe", "cls": "CabinetWClass"}, "explorer"),
        ({"proc": "obs64.exe", "cls": "Qt6QWindowIcon"}, "qt"),
        ({"proc": "idea64.exe", "cls": "SunAwtFrame"}, "java"),
        ({"proc": "regedit.exe", "cls": "RegEdit_RegEdit"}, "win32"),
    ]
    for kw, expected in cases:
        assert detect_app_family(_win(**kw)).family == expected


def test_chaos_error_envelopes_return_clean_json_without_unhandled_exceptions() -> None:
    cfg = GhostHandConfig(profile="full")
    mcp, rt = build_mcp_server(cfg, manage_background=False)
    vault = _win(proc="1Password.exe", title="1Password Vault")

    with (
        patch("ghosthand.mcp.tools.get_foreground_window_info", return_value=vault),
        patch("ghosthand.mcp.tools.get_window_info", return_value=None),
        patch.object(rt.visual_fx, "begin_activity", return_value=False),
        patch.object(rt.visual_fx, "end_activity"),
    ):
        checks = [
            ("press_keys", {"keys": "alt+f4"}),
            ("click", {"x": 500, "y": 500}),
            ("search_ui_elements", {"state_id": "st_9999", "refresh_if_stale": False}),
            ("act_batch", {"steps": [{"op": "navigate", "url": "javascript:alert(1)"}]}),
            ("app_action", {"app_id": "nonexistent_app", "action": "ping"}),
            ("background_click", {"hwnd": 999999999, "x": 10, "y": 10}),
        ]
        for tool_name, kwargs in checks:
            raw = mcp._tool_manager._tools[tool_name].fn(**kwargs)
            parsed = json.loads(raw)
            assert parsed["ok"] is False
            assert "error" in parsed and "message" in parsed
