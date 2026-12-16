"""Regression tests for all 5 real-world E2E findings from the MrBeast YouTube download test report."""

from __future__ import annotations

import json
import os
from pathlib import Path
import time
from unittest.mock import MagicMock, patch

import pytest

from ghosthand.apps.browser import BrowserDriver
from ghosthand.config import GhostHandConfig
from ghosthand.errors import GhostHandError
from ghosthand.input.verifier import ActionVerifier
from ghosthand.mcp.server import build_mcp_server
from ghosthand.types import Point, Rect, UIElement, UIStateSnapshot, WindowInfo
from ghosthand.uia.pruner import extract_browser_tabs, prune_uia_nodes
from ghosthand.uia.walker import RawUIANode
from ghosthand.win32 import api
from ghosthand.win32.events import WinEventMonitor
from ghosthand.win32.windows import maximize_window


def _node(
    raw_id: int,
    parent_raw_id: int | None,
    depth: int,
    name: str,
    control_type: str,
    bounds: Rect,
    *,
    class_name: str = "",
    patterns: tuple[str, ...] = (),
    is_focused: bool = False,
) -> RawUIANode:
    return RawUIANode(
        raw_id=raw_id,
        parent_raw_id=parent_raw_id,
        depth=depth,
        name=name,
        control_type=control_type,
        automation_id="",
        class_name=class_name,
        value=None,
        bounds=bounds,
        is_enabled=True,
        is_offscreen=False,
        is_focused=is_focused,
        patterns=patterns,
        hwnd=9001,
        runtime_id=(1, raw_id),
    )


def test_winevent_filters_own_pid_and_location_noise_so_wait_for_idle_settles() -> None:
    mon = WinEventMonitor()
    # 1. Own-PID event must be ignored completely
    with patch.object(api.user32, "GetWindowThreadProcessId", side_effect=lambda h, p: setattr(p._obj, "value", os.getpid())):
        mon._on_event(0, api.EVENT_OBJECT_FOCUS, 100, 0, 0, 0, 0)
    assert mon.latest_timestamp_ms() == 0
    assert mon.latest_structural_timestamp_ms() == 0

    # 2. Foreign-PID continuous LOCATIONCHANGE animation noise must NOT stall structural timestamp!
    with patch.object(api.user32, "GetWindowThreadProcessId", side_effect=lambda h, p: setattr(p._obj, "value", os.getpid() + 99)):
        mon._on_event(0, api.EVENT_OBJECT_LOCATIONCHANGE, 200, 0, 0, 0, 0)
    assert mon.latest_timestamp_ms() > 0
    assert mon.latest_structural_timestamp_ms() == 0

    # 3. wait_for_idle settles immediately despite recent LOCATIONCHANGE spam!
    with patch.object(WinEventMonitor, "is_running", new_callable=lambda: property(lambda self: True)):
        verifier = ActionVerifier(MagicMock(), mon)
        settled, waited_ms = verifier.wait_for_idle(idle_ms=150, max_wait_ms=1000)
        assert settled is True
        assert waited_ms < 120.0

    # 4. Structural event (EVENT_OBJECT_FOCUS) updates structural timestamp
    with patch.object(api.user32, "GetWindowThreadProcessId", side_effect=lambda h, p: setattr(p._obj, "value", os.getpid() + 99)):
        mon._on_event(0, api.EVENT_OBJECT_FOCUS, 200, 0, 0, 0, 0)
    assert mon.latest_structural_timestamp_ms() > 0


def test_maximize_window_restores_minimized_window_first_and_retries_under_tiling_wm() -> None:
    calls: list[int] = []
    zoom_states = iter([0, 1])  # First check not zoomed (tiling WM), second check zoomed!

    def _fake_show(hwnd: int, cmd: int) -> int:
        calls.append(cmd)
        return 1

    with (
        patch.object(api.user32, "IsWindow", return_value=1),
        patch.object(api.user32, "IsIconic", return_value=1),
        patch.object(api.user32, "IsZoomed", side_effect=lambda _h: next(zoom_states, 1)),
        patch.object(api.user32, "ShowWindow", side_effect=_fake_show),
        patch.object(time, "sleep"),
    ):
        assert maximize_window(12345) is True
        assert calls == [api.SW_RESTORE, api.SW_SHOWMAXIMIZED, api.SW_SHOWMAXIMIZED]


def test_pruner_preserves_youtube_in_document_aria_tabs_and_extracts_browser_tabs() -> None:
    ref = Rect(left=0, top=0, right=1920, bottom=1080)
    raw = [
        _node(1, None, 0, "MrBeast - YouTube - Brave", "Window", ref, class_name="Chrome_WidgetWin_1"),
        # Top browser tab strip (OUTSIDE Document)
        _node(2, 1, 1, "MrBeast - YouTube - Memory usage - 359 MB", "TabItem", Rect(left=40, top=8, right=240, bottom=40), patterns=("SelectionItem",), is_focused=True),
        _node(3, 1, 1, "Domain blocked - Brave", "TabItem", Rect(left=250, top=8, right=450, bottom=40), patterns=("SelectionItem",)),
        # Web Document
        _node(4, 1, 2, "MrBeast - YouTube", "Document", Rect(left=0, top=90, right=1920, bottom=1080), patterns=("Scroll",)),
        _node(5, 4, 3, "tabsContainer", "Group", Rect(left=100, top=320, right=900, bottom=370)),
        # In-page ARIA channel tabs (INSIDE Document!)
        _node(6, 5, 4, "Home", "TabItem", Rect(left=110, top=325, right=180, bottom=365), patterns=("SelectionItem",)),
        _node(7, 5, 4, "Videos", "TabItem", Rect(left=190, top=325, right=270, bottom=365), patterns=("SelectionItem",)),
        _node(8, 5, 4, "Shorts", "TabItem", Rect(left=280, top=325, right=360, bottom=365), patterns=("SelectionItem",)),
    ]

    # 1. extract_browser_tabs grabs top-bar tabs only (cleaning memory suffix), NOT YouTube's inner tabs!
    tabs = extract_browser_tabs(raw)
    assert [t["title"] for t in tabs] == ["MrBeast - YouTube", "Domain blocked - Brave"]

    # 2. content_only=True strips browser chrome tabs (2, 3) while KEEPING YouTube's Videos & Shorts tabs (6, 7, 8)!
    kept = prune_uia_nodes(raw, reference_bounds=ref, content_only=True)
    kept_names = {e.name for e in kept}
    assert "Domain blocked - Brave" not in kept_names
    assert {"Home", "Videos", "Shorts"}.issubset(kept_names)


def test_pruner_compacts_32770_save_as_dialog_items_view() -> None:
    ref = Rect(left=100, top=100, right=900, bottom=700)
    raw = [
        _node(1, None, 0, "Save As", "Window", ref, class_name="#32770"),
        _node(2, 1, 1, "Items View", "List", Rect(left=250, top=180, right=880, bottom=550), class_name="UIItemsView"),
    ]
    # Add 80 noisy file rows + header cells inside Items View
    nid = 3
    for i in range(40):
        raw.append(_node(nid, 2, 2, f"file_{i}.mp4", "ListItem", Rect(left=260, top=200 + i * 5, right=700, bottom=215 + i * 5)))
        nid += 1
        raw.append(_node(nid, nid - 1, 3, "Date modified", "Edit", Rect(left=500, top=200 + i * 5, right=620, bottom=215 + i * 5)))
        nid += 1
    # Key Save dialog controls after Items View
    raw.append(_node(nid, 1, 1, "File name:", "Edit", Rect(left=250, top=580, right=740, bottom=605), patterns=("Value",)))
    raw.append(_node(nid + 1, 1, 1, "Save", "Button", Rect(left=700, top=640, right=780, bottom=670), patterns=("Invoke",)))
    raw.append(_node(nid + 2, 1, 1, "Cancel", "Button", Rect(left=790, top=640, right=870, bottom=670), patterns=("Invoke",)))

    kept = prune_uia_nodes(raw, reference_bounds=ref, content_only=False)
    names = {e.name for e in kept}
    assert len(kept) < 15  # Collapsed 80+ noisy Items View nodes down to compact dialog!
    assert {"File name:", "Save", "Cancel"}.issubset(names)


def test_act_batch_returns_ui_tree_verified_change_and_honors_prefer_uia_false_on_combobox() -> None:
    cfg = GhostHandConfig(profile="full")
    mcp, rt = build_mcp_server(cfg, manage_background=False)
    win = WindowInfo(
        hwnd=9001,
        pid=1234,
        tid=5678,
        title="YouTube - Brave",
        class_name="Chrome_WidgetWin_1",
        process_name="brave.exe",
        executable_path="C:\\brave.exe",
        bounds=Rect(left=0, top=0, right=1920, bottom=1080),
        client_bounds=Rect(left=0, top=0, right=1920, bottom=1080),
        is_visible=True,
        is_minimized=False,
        is_maximized=True,
        is_foreground=True,
        is_cloaked=False,
        z_order=1,
        dpi=144,
    )
    combo = UIElement(
        element_id="e34",
        som_id=34,
        name="Rechercher",
        control_type="ComboBox",
        bounds=Rect(left=500, top=90, right=1100, bottom=130),
        center=Point(x=800, y=110),
        patterns=("Value", "ExpandCollapse"),
        hwnd=9001,
    )
    snap_before = UIStateSnapshot(
        state_id="st_0001",
        timestamp_ms=int(time.time() * 1000),
        scope_hwnd=9001,
        reference_bounds=win.bounds,
        foreground_window=win,
        elements=(combo,),
    )
    snap_after = UIStateSnapshot(
        state_id="st_0002",
        timestamp_ms=int(time.time() * 1000) + 100,
        scope_hwnd=9001,
        reference_bounds=win.bounds,
        foreground_window=win,
        elements=(combo,),
        browser_tabs=({"title": "MrBeast - YouTube", "is_focused": True},),
        cdp_available=False,
        tree_text='e1 Window "YouTube - Brave"\n  e34 [#34] ComboBox "Rechercher"',
    )
    rt.store.record(snap_before)
    batch_tool = mcp._tool_manager._tools["act_batch"]

    with (
        patch("ghosthand.mcp.tools.get_foreground_window_info", return_value=win),
        patch("ghosthand.mcp.tools.execute_element_pattern") as mock_uia_pat,
        patch.object(rt.mouse, "click") as mock_click,
        patch.object(rt.keyboard, "press_chord") as mock_chord,
        patch.object(rt.keyboard, "press_key") as mock_key,
        patch.object(rt.keyboard, "type_text", return_value="sendinput.unicode") as mock_type,
        patch.object(rt.observer, "observe", return_value=snap_after),
        patch.object(rt.visual_fx, "begin_activity", return_value=False),
        patch.object(rt.visual_fx, "end_activity"),
        patch.object(time, "sleep"),
    ):
        res = json.loads(
            batch_tool.fn(
                steps=[
                    {"op": "click", "element_id": "e34", "prefer_uia": False},
                    {"op": "type_text", "text": "MrBeast", "clear_first": True, "press_enter": True},
                ],
                state_id="st_0001",
                reobserve=True,
            )
        )
        assert res["ok"] is True
        # Hardware click MUST be used for ComboBox / prefer_uia=False — NEVER UIA InvokePattern!
        mock_uia_pat.assert_not_called()
        mock_click.assert_called_once()
        mock_chord.assert_any_call("ctrl+a")
        mock_key.assert_any_call("backspace")
        mock_type.assert_called_once_with("MrBeast", press_enter=True)
        # reobserve=True returns ui_tree, foreground_window, browser_tabs, cdp_available directly!
        assert "Rechercher" in res["details"]["ui_tree"]
        assert res["details"]["browser_tabs"] == [{"title": "MrBeast - YouTube", "is_focused": True}]
        assert res["details"]["cdp_available"] is False


def test_browser_driver_list_tabs_and_get_downloads(tmp_path: Path) -> None:
    driver = BrowserDriver()
    cfg = GhostHandConfig()
    _, rt = build_mcp_server(cfg, manage_background=False)

    # 1. list_tabs via UIA fallback (when CDP has 0 targets)
    raw_tabs = [
        _node(1, None, 0, "Brave", "Window", Rect(left=0, top=0, right=1920, bottom=1080)),
        _node(2, 1, 1, "MrBeast - YouTube - Memory usage - 120 MB", "TabItem", Rect(left=10, top=5, right=200, bottom=35)),
        _node(3, 1, 1, "Domain blocked - Brave", "TabItem", Rect(left=210, top=5, right=400, bottom=35)),
    ]
    with (
        patch("ghosthand.apps.browser.discover_cdp_targets", return_value=[]),
        patch.object(driver, "ensure_target_focused", return_value=9001),
        patch("ghosthand.apps.browser.walk_uia_tree", return_value=raw_tabs),
    ):
        res_tabs = driver.execute("list_tabs", {}, rt)
        assert res_tabs.ok is True
        assert res_tabs.details["source"] == "uia"
        assert [t["title"] for t in res_tabs.details["tabs"]] == ["MrBeast - YouTube", "Domain blocked - Brave"]

    # 2. get_downloads flags partial <3MiB video AND in-progress .crdownload, blocks outside-home paths
    dl = tmp_path / "Downloads"
    dl.mkdir()
    partial_mp4 = dl / "MrBeast.mp4"
    partial_mp4.write_bytes(b"\x00" * (2 * 1024 * 1024))  # 2 MiB partial buffer
    in_prog = dl / "Unconfirmed 12345.crdownload"
    in_prog.write_bytes(b"\x00" * (5 * 1024 * 1024))

    with patch.object(Path, "home", return_value=tmp_path):
        res_dl = driver.execute("get_downloads", {"limit": 5}, rt)
        assert res_dl.ok is True
        by_name = {f["name"]: f for f in res_dl.details["files"]}
        assert by_name["Unconfirmed 12345.crdownload"]["is_in_progress"] is True
        assert "warning" in by_name["MrBeast.mp4"]

        with pytest.raises(GhostHandError):
            driver.execute("get_downloads", {"directory": "C:\\Windows\\System32"}, rt)
