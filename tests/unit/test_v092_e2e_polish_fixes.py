"""Regression tests for v0.9.2 E2E report fixes and proactive stability hardening."""

from __future__ import annotations

import json
import time
from unittest.mock import patch

from PIL import Image

from ghosthand.config import GhostHandConfig
from ghosthand.input.verifier import VerificationOutcome
from ghosthand.mcp.server import build_mcp_server
from ghosthand.types import Point, Rect, UIElement, UIStateSnapshot, WindowInfo
from ghosthand.uia.adapters import detect_app_family
from ghosthand.uia.pruner import detect_modal_dialog, extract_browser_tabs, prune_uia_nodes
from ghosthand.uia.walker import RawUIANode


def _node(
    raw_id: int,
    parent_id: int | None,
    depth: int,
    name: str,
    control_type: str,
    bounds: Rect,
    *,
    class_name: str = "",
    patterns: tuple[str, ...] = (),
    is_focused: bool = False,
    is_selected: bool = False,
) -> RawUIANode:
    return RawUIANode(
        raw_id=raw_id,
        parent_raw_id=parent_id,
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
        runtime_id=(raw_id,),
        is_password=False,
        is_selected=is_selected,
    )


def _brave_win(title: str = "Trending Python repositories on GitHub today - Brave") -> WindowInfo:
    b = Rect(left=72, top=57, right=1920, bottom=1080)
    return WindowInfo(
        hwnd=9001,
        pid=4321,
        tid=1111,
        title=title,
        class_name="Chrome_WidgetWin_1",
        process_name="brave.exe",
        executable_path="C:\\brave.exe",
        bounds=b,
        client_bounds=b,
        is_visible=True,
        is_minimized=False,
        is_maximized=True,
        is_foreground=True,
        is_cloaked=False,
        z_order=1,
        dpi=144,
    )


def test_content_only_strips_brave_toolbar_extensions_and_bookmarks_when_document_exists() -> None:
    ref = Rect(left=0, top=0, right=1920, bottom=1080)
    raw = [
        _node(1, None, 0, "GitHub Trending - Brave", "Window", ref, class_name="Chrome_WidgetWin_1"),
        # Browser chrome siblings outside Document (previously leaked!)
        _node(2, 1, 1, "Minimise", "Button", Rect(left=1780, top=4, right=1820, bottom=32), patterns=("Invoke",)),
        _node(3, 1, 1, "Restore", "Button", Rect(left=1820, top=4, right=1860, bottom=32), patterns=("Invoke",)),
        _node(4, 1, 1, "Bookmark this tab", "Button", Rect(left=1500, top=42, right=1530, bottom=70), patterns=("Invoke",)),
        _node(5, 1, 1, "Brave Shields", "Button", Rect(left=1540, top=42, right=1570, bottom=70), patterns=("Invoke",)),
        _node(6, 1, 1, "My Saved Bookmark", "Hyperlink", Rect(left=20, top=76, right=140, bottom=96), patterns=("Invoke",)),
        # Web Document and its descendants
        _node(7, 1, 2, "Trending Python repositories", "Document", Rect(left=0, top=100, right=1920, bottom=1080)),
        _node(8, 7, 3, "BitterSecurity / Decepticon", "Hyperlink", Rect(left=220, top=280, right=620, bottom=310), patterns=("Invoke",)),
    ]
    kept = prune_uia_nodes(raw, reference_bounds=ref, content_only=True)
    kept_names = [e.name for e in kept]
    assert kept_names == ["GitHub Trending - Brave", "Trending Python repositories", "BitterSecurity / Decepticon"]


def test_extract_browser_tabs_marks_active_tab_via_is_selected_and_window_title_fallback() -> None:
    ref = Rect(left=0, top=0, right=1920, bottom=1080)
    # 1. SelectionItem.IsSelected marks the active tab even when HasKeyboardFocus is False
    raw_selected = [
        _node(1, None, 0, "GitHub Trending - Brave", "Window", ref),
        _node(2, 1, 1, "YouTube", "TabItem", Rect(left=10, top=4, right=180, bottom=36), is_selected=False, is_focused=False),
        _node(3, 1, 1, "GitHub Trending - Memory usage - 180 MB", "TabItem", Rect(left=190, top=4, right=380, bottom=36), is_selected=True, is_focused=False),
    ]
    tabs1 = extract_browser_tabs(raw_selected)
    assert tabs1[0]["is_active"] is False and tabs1[0]["is_selected"] is False
    assert tabs1[1]["title"] == "GitHub Trending"
    assert tabs1[1]["is_active"] is True and tabs1[1]["is_selected"] is True

    # 2. Fallback when Chromium omits IsSelected: match against root Window title
    raw_fallback = [
        _node(1, None, 0, "Decepticon - Brave", "Window", ref),
        _node(2, 1, 1, "YouTube", "TabItem", Rect(left=10, top=4, right=180, bottom=36)),
        _node(3, 1, 1, "Decepticon", "TabItem", Rect(left=190, top=4, right=380, bottom=36)),
    ]
    tabs2 = extract_browser_tabs(raw_fallback)
    assert tabs2[0]["is_active"] is False
    assert tabs2[1]["is_active"] is True


def test_observer_retries_unmaterialized_chromium_document_and_invalidates_uia_cache() -> None:
    cfg = GhostHandConfig(profile="full")
    _, rt = build_mcp_server(cfg, manage_background=False)
    win = _brave_win()
    ref = win.bounds

    toolbar_only = [
        _node(1, None, 0, win.title, "Window", ref, class_name="Chrome_WidgetWin_1"),
        _node(2, 1, 1, "Reload", "Button", Rect(left=100, top=60, right=130, bottom=90), patterns=("Invoke",)),
    ]
    with_document = toolbar_only + [
        _node(3, 1, 2, "Trending Python", "Document", Rect(left=72, top=140, right=1920, bottom=1080)),
        _node(4, 3, 3, "BitterSecurity / Decepticon", "Hyperlink", Rect(left=200, top=300, right=500, bottom=340), patterns=("Invoke",)),
    ]
    walk_returns = iter([toolbar_only, with_document, with_document])

    with (
        patch("ghosthand.state.observer.enumerate_monitors", return_value=[]),
        patch("ghosthand.state.observer.enumerate_windows", return_value=[win]),
        patch("ghosthand.state.observer.get_foreground_window_info", return_value=win),
        patch("ghosthand.state.observer.get_window_info", return_value=win),
        patch("ghosthand.state.observer.discover_cdp_targets", return_value=[]),
        patch("ghosthand.state.observer.walk_uia_tree", side_effect=lambda **_kw: next(walk_returns)) as mock_walk,
        patch("ghosthand.state.observer.time.sleep") as mock_sleep,
    ):
        snap1 = rt.observer.observe(hwnd=win.hwnd, include_screenshot=False, content_only=True)
        # First walk returned 0 Documents -> retried once after 0.30s and materialized the Document!
        assert mock_walk.call_count == 2
        mock_sleep.assert_called_once_with(0.30)
        assert any(e.control_type == "Document" for e in snap1.elements)

        # Invalidating UIA cache forces a fresh walk on next observe
        rt.observer.invalidate_uia_cache()
        assert rt.observer._uia_cache_key is None
        snap2 = rt.observer.observe(hwnd=win.hwnd, include_screenshot=False, content_only=True)
        assert mock_walk.call_count == 3
        assert snap2.state_id != snap1.state_id


def test_scroll_verifies_visual_roi_change_and_act_batch_settles_scroll_and_exposes_reference_bounds() -> None:
    cfg = GhostHandConfig(profile="full")
    assert cfg.visual_fx.fps == 120
    mcp, rt = build_mcp_server(cfg, manage_background=False)
    win = _brave_win()
    snap_after = UIStateSnapshot(
        state_id="st_0002",
        timestamp_ms=int(time.time() * 1000),
        scope_hwnd=None,
        reference_bounds=Rect(left=0, top=0, right=1920, bottom=1080),
        foreground_window=win,
        elements=(),
        tree_text='e1 Window "Trending Python repositories on GitHub today - Brave"',
    )

    scroll_tool = mcp._tool_manager._tools["scroll"]
    batch_tool = mcp._tool_manager._tools["act_batch"]
    fake_img = Image.new("RGB", (100, 100), (10, 10, 10))
    fake_outcome = VerificationOutcome(
        changed=True,
        visual_change_ratio=0.42,
        events_observed=0,
        settled=True,
        waited_ms=25.0,
    )

    # 1. Standalone scroll reports verified_change=True via ROI visual diff even with 0 WinEvents
    with (
        patch("ghosthand.mcp.tools.get_foreground_window_info", return_value=win),
        patch.object(rt.mouse, "scroll"),
        patch.object(rt.verifier, "capture_baseline", return_value=(fake_img, 1000)),
        patch.object(rt.verifier, "verify_after_action", return_value=fake_outcome),
        patch.object(rt.visual_fx, "begin_activity", return_value=False),
        patch.object(rt.visual_fx, "end_activity"),
        patch("ghosthand.mcp.tools.time.sleep"),
    ):
        res_scr = json.loads(scroll_tool.fn(direction="down", amount=6, x=500, y=580))
        assert res_scr["ok"] is True
        assert res_scr["verified_change"] is True
        assert res_scr["visual_change_ratio"] == 0.42

    # 2. act_batch with scroll + reobserve=True settles 0.24s and includes reference_bounds + coord_space
    sleeps: list[float] = []
    with (
        patch("ghosthand.mcp.tools.get_foreground_window_info", return_value=win),
        patch.object(rt.mouse, "scroll"),
        patch.object(rt.observer, "observe", return_value=snap_after),
        patch.object(rt.visual_fx, "begin_activity", return_value=False),
        patch.object(rt.visual_fx, "end_activity"),
        patch("ghosthand.mcp.tools.time.sleep", side_effect=lambda s: sleeps.append(s)),
    ):
        res_batch = json.loads(
            batch_tool.fn(
                steps=[{"op": "scroll", "direction": "up", "amount": 3}],
                reobserve=True,
            )
        )
        assert res_batch["ok"] is True
        assert any(abs(s - 0.24) < 0.01 for s in sleeps)
        assert res_batch["details"]["coord_space"] == "normalized_0_1000"
        assert res_batch["details"]["reference_bounds"] == {"left": 0, "top": 0, "right": 1920, "bottom": 1080}


def test_detect_modal_dialog_identifies_win32_and_winui_dialogs() -> None:
    dlg_win = WindowInfo(
        hwnd=555,
        pid=1,
        tid=1,
        title="Notepad",
        class_name="#32770",
        process_name="Notepad.exe",
        executable_path="Notepad.exe",
        bounds=Rect(left=400, top=300, right=800, bottom=500),
        is_visible=True,
        is_minimized=False,
        is_maximized=False,
        is_foreground=True,
        is_cloaked=False,
        z_order=0,
    )
    assert detect_modal_dialog(dlg_win, ()) is True

    winui_dlg = UIElement(
        element_id="e2",
        som_id=None,
        name="Cannot find the Readme.txt file.",
        control_type="Dialog",
        class_name="ContentDialog",
        bounds=Rect(left=400, top=300, right=800, bottom=500),
        center=Point(x=600, y=400),
    )
    assert detect_modal_dialog(_brave_win(), (winui_dlg,)) is True
    assert detect_modal_dialog(_brave_win(), ()) is False


def test_duplicate_title_browser_tabs_not_collapsed_and_win11_notepad_classified_winui3() -> None:
    ref = Rect(left=0, top=0, right=1920, bottom=1080)
    raw = [
        _node(1, None, 0, "Decepticon - Brave", "Window", ref),
        _node(2, 1, 1, "Decepticon", "TabItem", Rect(left=10, top=4, right=180, bottom=36)),
        _node(3, 1, 1, "Trending", "TabItem", Rect(left=190, top=4, right=360, bottom=36)),
        _node(4, 1, 1, "Decepticon", "TabItem", Rect(left=370, top=4, right=540, bottom=36)),
    ]
    tabs = extract_browser_tabs(raw)
    assert len(tabs) == 3  # Both identical-title tabs preserved with distinct indices!
    assert [t["index"] for t in tabs] == [0, 1, 2]
    # Rightmost matching tab marked active when IsSelected wasn't exposed
    assert tabs[0]["is_active"] is False
    assert tabs[2]["is_active"] is True

    win11_notepad = WindowInfo(
        hwnd=777,
        pid=5440,
        tid=1,
        title="Untitled - Notepad",
        class_name="Notepad",
        process_name="Notepad.exe",
        executable_path=r"C:\Program Files\WindowsApps\Microsoft.WindowsNotepad_11.2609.11.0_x64__8wekyb3d8bbwe\Notepad\Notepad.exe",
        bounds=Rect(left=100, top=100, right=900, bottom=700),
        is_visible=True,
        is_minimized=False,
        is_maximized=False,
        is_foreground=True,
        is_cloaked=False,
        z_order=0,
    )
    assert detect_app_family(win11_notepad).family == "winui3"


def test_type_text_modal_spawn_and_manage_window_launch_app_telemetry() -> None:
    cfg = GhostHandConfig(profile="full")
    mcp, rt = build_mcp_server(cfg, manage_background=False)
    save_win = _brave_win(title="Save as")
    confirm_win = WindowInfo(
        hwnd=5377104,
        pid=5440,
        tid=1,
        title="Confirm Save As",
        class_name="#32770",
        process_name="Notepad.exe",
        executable_path="Notepad.exe",
        bounds=Rect(left=500, top=400, right=900, bottom=550),
        is_visible=True,
        is_minimized=False,
        is_maximized=False,
        is_foreground=True,
        is_cloaked=False,
        z_order=0,
    )

    type_tool = mcp._tool_manager._tools["type_text"]
    manage_tool = mcp._tool_manager._tools["manage_window"]
    launch_tool = mcp._tool_manager._tools["launch_app"]

    fg_seq = iter([save_win, save_win, confirm_win])
    with (
        patch("ghosthand.mcp.tools.get_foreground_window_info", side_effect=lambda: next(fg_seq, confirm_win)),
        patch.object(rt.keyboard, "type_text", return_value="sendinput.unicode"),
        patch.object(rt, "choreograph_typing"),
        patch.object(rt.visual_fx, "begin_activity", return_value=False),
        patch.object(rt.visual_fx, "end_activity"),
        patch("ghosthand.mcp.tools.time.sleep"),
    ):
        res_t = json.loads(type_tool.fn(text="report.md", press_enter=True))
        assert res_t["ok"] is True
        assert res_t["verified_change"] is True
        assert res_t["details"]["foreground_changed"] is True
        assert res_t["details"]["foreground_window"]["title"] == "Confirm Save As"

    with (
        patch("ghosthand.mcp.tools.get_window_info", return_value=confirm_win),
        patch("ghosthand.mcp.tools.close_window", return_value=True),
        patch.object(rt.visual_fx, "begin_activity", return_value=False),
        patch.object(rt.visual_fx, "end_activity"),
    ):
        res_m = json.loads(manage_tool.fn(hwnd=5377104, operation="close"))
        assert res_m["ok"] is True
        assert res_m["verified_change"] is True
        assert res_m["elapsed_ms"] >= 0.0

    with (
        patch("ghosthand.mcp.tools.win_launch_app", return_value=(5440, confirm_win)),
        patch.object(rt.visual_fx, "begin_activity", return_value=False),
        patch.object(rt.visual_fx, "end_activity"),
    ):
        res_l = json.loads(launch_tool.fn(target="notepad.exe"))
        assert res_l["ok"] is True
        assert res_l["verified_change"] is True

