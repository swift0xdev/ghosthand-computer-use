"""Regression tests for the 6 live E2E issues reported after v0.9.0 testing."""

from __future__ import annotations

import json
from pathlib import Path
import threading
import time
from unittest.mock import patch

from ghosthand.apps.browser import BrowserDriver
from ghosthand.config import GhostHandConfig
from ghosthand.mcp.server import build_mcp_server
from ghosthand.types import Point, Rect, UIElement, UIStateSnapshot, WindowInfo
from ghosthand.uia.pruner import detect_raw_media_stream
from ghosthand.win32 import api
from ghosthand.win32.windows import maximize_window


def _browser_win(
    *,
    hwnd: int = 9001,
    title: str = "YouTube - Brave",
    bounds: Rect | None = None,
    is_maximized: bool = True,
) -> WindowInfo:
    b = bounds or Rect(left=0, top=0, right=1920, bottom=1080)
    return WindowInfo(
        hwnd=hwnd,
        pid=4321,
        tid=1111,
        title=title,
        class_name="Chrome_WidgetWin_1",
        process_name="brave.exe",
        executable_path="C:\\Program Files\\BraveSoftware\\Brave-Browser\\Application\\brave.exe",
        bounds=b,
        client_bounds=b,
        is_visible=True,
        is_minimized=False,
        is_maximized=is_maximized,
        is_foreground=True,
        is_cloaked=False,
        z_order=1,
        dpi=144,
    )


def test_act_batch_ctrl_t_then_navigate_settles_and_selects_all_before_typing() -> None:
    cfg = GhostHandConfig(profile="full")
    mcp, rt = build_mcp_server(cfg, manage_background=False)
    win = _browser_win()
    snap = UIStateSnapshot(
        state_id="st_0001",
        timestamp_ms=int(time.time() * 1000),
        scope_hwnd=win.hwnd,
        reference_bounds=win.bounds,
        foreground_window=win,
        elements=(),
    )
    rt.store.record(snap)
    batch_tool = mcp._tool_manager._tools["act_batch"]

    events: list[str] = []

    def _rec_chord(keys: str, **_kw: object) -> list[str]:
        events.append(f"chord:{keys}")
        return keys.split("+")

    def _rec_key(key: str, **_kw: object) -> None:
        events.append(f"key:{key}")

    def _rec_type(text: str, *, press_enter: bool = False, **_kw: object) -> str:
        events.append(f"type:{text}:enter={press_enter}")
        return "sendinput.unicode"

    def _rec_sleep(sec: float) -> None:
        events.append(f"sleep:{sec:.2f}")

    with (
        patch("ghosthand.mcp.tools.get_foreground_window_info", return_value=win),
        patch("ghosthand.apps.browser.discover_cdp_targets", return_value=[]),
        patch.object(rt.keyboard, "press_chord", side_effect=_rec_chord),
        patch.object(rt.keyboard, "press_key", side_effect=_rec_key),
        patch.object(rt.keyboard, "type_text", side_effect=_rec_type),
        patch.object(rt, "choreograph_shortcut"),
        patch.object(rt.visual_fx, "begin_activity", return_value=False),
        patch.object(rt.visual_fx, "end_activity"),
        patch("ghosthand.mcp.tools.time.sleep", side_effect=_rec_sleep),
        patch("ghosthand.apps.browser.time.sleep", side_effect=_rec_sleep),
    ):
        res = json.loads(
            batch_tool.fn(
                steps=[
                    {"op": "press_keys", "keys": "ctrl+t"},
                    {"op": "navigate", "url": "https://www.youtube.com/@MrBeast/videos"},
                ],
                reobserve=False,
            )
        )
        assert res["ok"] is True
        assert res["details"]["executed_steps"][1]["method"] == "omnibox"
        # Must settle after ctrl+t before firing ctrl+l, then select-all + backspace + type + enter
        idx_t = events.index("chord:ctrl+t")
        idx_l = events.index("chord:ctrl+l")
        assert any(e.startswith("sleep:0.28") for e in events[idx_t:idx_l])
        assert events[idx_l:] == [
            "chord:ctrl+l",
            "sleep:0.09",
            "chord:ctrl+a",
            "sleep:0.03",
            "key:backspace",
            "sleep:0.03",
            "type:https://www.youtube.com/@MrBeast/videos:enter=False",
            "sleep:0.06",
            "key:enter",
            "sleep:0.11",
        ]


def test_search_ui_elements_detects_stale_state_and_auto_refreshes_or_warns() -> None:
    cfg = GhostHandConfig(profile="full")
    mcp, rt = build_mcp_server(cfg, manage_background=False)
    old_win = _browser_win(title="YouTube - Brave")
    new_win = _browser_win(title="MrBeast - YouTube - Brave")

    old_snap = UIStateSnapshot(
        state_id="st_0001",
        timestamp_ms=int(time.time() * 1000),
        scope_hwnd=old_win.hwnd,
        reference_bounds=old_win.bounds,
        foreground_window=old_win,
        elements=(
            UIElement(
                element_id="e1",
                som_id=1,
                name="Home Feed",
                control_type="Button",
                bounds=Rect(left=10, top=10, right=100, bottom=40),
                center=Point(x=55, y=25),
            ),
        ),
    )
    fresh_snap = UIStateSnapshot(
        state_id="st_0002",
        timestamp_ms=int(time.time() * 1000) + 50,
        scope_hwnd=new_win.hwnd,
        reference_bounds=new_win.bounds,
        foreground_window=new_win,
        elements=(
            UIElement(
                element_id="e9",
                som_id=9,
                name="Videos",
                control_type="TabItem",
                bounds=Rect(left=200, top=320, right=280, bottom=360),
                center=Point(x=240, y=340),
            ),
        ),
    )
    rt.store.record(old_snap)
    search_tool = mcp._tool_manager._tools["search_ui_elements"]

    with (
        patch("ghosthand.mcp.tools.get_foreground_window_info", return_value=new_win),
        patch.object(rt.observer, "observe", return_value=fresh_snap) as mock_obs,
    ):
        # 1. With refresh_if_stale=False -> warns about staleness without re-observing
        res_warn = json.loads(search_tool.fn(query="Videos", state_id="st_0001", refresh_if_stale=False))
        assert res_warn["ok"] is True
        assert res_warn["stale"] is True
        assert res_warn["refreshed"] is False
        assert "title changed" in res_warn["stale_warning"]
        assert res_warn["count"] == 0
        mock_obs.assert_not_called()

        # 2. Default (refresh_if_stale=True) -> automatically refreshes and finds "Videos" in st_0002
        res_fresh = json.loads(search_tool.fn(query="Videos", state_id="st_0001"))
        assert res_fresh["ok"] is True
        assert res_fresh["stale"] is True
        assert res_fresh["refreshed"] is True
        assert res_fresh["state_id"] == "st_0002"
        assert res_fresh["requested_state_id"] == "st_0001"
        assert res_fresh["count"] == 1
        assert res_fresh["matches"][0]["name"] == "Videos"
        mock_obs.assert_called_once()


def test_maximize_window_sends_syscommand_and_manage_window_reports_tiling_wm_bounds() -> None:
    posts: list[tuple[int, int, int, int]] = []
    with (
        patch.object(api.user32, "IsWindow", return_value=1),
        patch.object(api.user32, "IsIconic", return_value=0),
        patch.object(api.user32, "IsZoomed", return_value=0),
        patch.object(api.user32, "ShowWindow", return_value=1),
        patch.object(api.user32, "PostMessageW", side_effect=lambda *a: posts.append(a) or 1),
        patch("ghosthand.win32.windows.time.sleep"),
    ):
        assert maximize_window(9001) is True
        assert (9001, api.WM_SYSCOMMAND, api.SC_MAXIMIZE, 0) in posts

    cfg = GhostHandConfig(profile="full")
    mcp, rt = build_mcp_server(cfg, manage_background=False)
    tiled_win = _browser_win(
        bounds=Rect(left=87, top=72, right=1905, bottom=1065),
        is_maximized=False,
    )
    manage_tool = mcp._tool_manager._tools["manage_window"]

    with (
        patch("ghosthand.mcp.tools.get_window_info", return_value=tiled_win),
        patch("ghosthand.mcp.tools.maximize_window", return_value=True),
        patch.object(rt.visual_fx, "begin_activity", return_value=False),
        patch.object(rt.visual_fx, "end_activity"),
    ):
        res = json.loads(manage_tool.fn(hwnd=9001, operation="maximize"))
        assert res["ok"] is True
        assert res["details"]["is_maximized"] is False
        assert res["details"]["bounds"] == {"left": 87, "top": 72, "right": 1905, "bottom": 1065}
        assert "tiling" in res["details"]["warning"].lower()


def test_list_tabs_walks_chrome_skipping_documents_and_falls_back_to_cached_tabs() -> None:
    driver = BrowserDriver()
    cfg = GhostHandConfig()
    _, rt = build_mcp_server(cfg, manage_background=False)
    win = _browser_win()
    rt.store.record(
        UIStateSnapshot(
            state_id="st_0001",
            timestamp_ms=int(time.time() * 1000),
            scope_hwnd=win.hwnd,
            reference_bounds=win.bounds,
            foreground_window=win,
            browser_tabs=(
                {"title": "YouTube", "is_focused": False},
                {"title": "SSYouTube", "is_focused": True},
            ),
        )
    )

    with (
        patch("ghosthand.apps.browser.discover_cdp_targets", return_value=[]),
        patch.object(driver, "ensure_target_focused", return_value=win.hwnd),
        patch("ghosthand.apps.browser.walk_uia_tree", return_value=[]) as mock_walk,
    ):
        res = driver.execute("list_tabs", {}, rt)
        assert res.ok is True
        assert mock_walk.call_args.kwargs["max_depth"] >= 14
        assert mock_walk.call_args.kwargs["skip_document_children"] is True
        assert res.details["source"] == "uia_cached"
        assert [t["title"] for t in res.details["tabs"]] == ["YouTube", "SSYouTube"]


def test_get_downloads_prioritizes_crdownload_and_flags_stalled_vs_growing(tmp_path: Path) -> None:
    driver = BrowserDriver()
    cfg = GhostHandConfig()
    _, rt = build_mcp_server(cfg, manage_background=False)
    dl = tmp_path / "Downloads"
    dl.mkdir()

    # Create an older in-progress .crdownload PLUS 6 newer completed files (with limit=3, .crdownload MUST still appear!)
    stalled = dl / "Unconfirmed 777123.crdownload"
    stalled.write_bytes(b"\x00" * (1024 * 1024))
    old_t = time.time() - 120.0
    import os

    os.utime(stalled, (old_t, old_t))
    for i in range(6):
        (dl / f"newer_{i}.txt").write_text("ok", encoding="utf-8")

    with patch.object(Path, "home", return_value=tmp_path):
        # 1. Stalled .crdownload (0 bytes written over 300ms sample)
        res_stalled = driver.execute("get_downloads", {"limit": 3, "sample_ms": 300}, rt)
        assert res_stalled.ok is True
        assert res_stalled.details["in_progress_count"] == 1
        assert res_stalled.details["stalled_count"] == 1
        first_file = res_stalled.details["files"][0]
        assert first_file["name"] == "Unconfirmed 777123.crdownload"
        assert first_file["is_in_progress"] is True
        assert first_file["is_stalled"] is True
        assert first_file["bytes_delta"] == 0
        assert "STALLED" in first_file["warning"]

        # 2. Growing .crdownload (writes bytes during sample window -> is_growing=True, is_stalled=False)
        def _writer() -> None:
            time.sleep(0.08)
            with stalled.open("ab") as fh:
                fh.write(b"\x01" * 65536)

        th = threading.Thread(target=_writer, daemon=True)
        th.start()
        res_grow = driver.execute("get_downloads", {"limit": 3, "sample_ms": 300}, rt)
        th.join(timeout=1.0)
        grow_file = res_grow.details["files"][0]
        assert grow_file["is_in_progress"] is True
        assert grow_file["is_growing"] is True
        assert grow_file["is_stalled"] is False
        assert grow_file["bytes_delta"] == 65536
        assert "warning" not in grow_file


def test_videoplayback_detection_warns_in_observe_and_blocks_ctrl_s_unless_forced() -> None:
    cfg = GhostHandConfig(profile="full")
    mcp, rt = build_mcp_server(cfg, manage_background=False)
    vp_win = _browser_win(title="videoplayback (640×360) - Brave")
    vp_snap = UIStateSnapshot(
        state_id="st_0001",
        timestamp_ms=int(time.time() * 1000),
        scope_hwnd=vp_win.hwnd,
        reference_bounds=vp_win.bounds,
        foreground_window=vp_win,
        browser_tabs=({"title": "videoplayback", "is_focused": True},),
        elements=(
            UIElement(
                element_id="e1",
                som_id=1,
                name="Address and search bar",
                control_type="Edit",
                value="https://rr4---sn-abc.googlevideo.com/videoplayback?expire=12345",
                bounds=Rect(left=100, top=40, right=1400, bottom=72),
                center=Point(x=750, y=56),
            ),
        ),
    )
    rt.store.record(vp_snap)

    # 1. Helper detects videoplayback
    warn = detect_raw_media_stream(vp_win, vp_snap)
    assert warn is not None and "videoplayback" in warn.lower()

    # 2. observe_desktop surfaces raw_media_stream_detected + warnings
    obs_tool = mcp._tool_manager._tools["observe_desktop"]
    with (
        patch.object(rt.observer, "observe", return_value=vp_snap),
        patch.object(rt.visual_fx, "begin_activity", return_value=False),
        patch.object(rt.visual_fx, "end_activity"),
    ):
        obs_out = obs_tool.fn(include_screenshot=False)
        payload = json.loads(obs_out[0].text)
        assert payload["raw_media_stream_detected"] is True
        assert payload["coord_space"] == "normalized_0_1000"
        assert payload["warnings"]

    # 3. press_keys("ctrl+s") warns and refuses BEFORE starting a stalled download, unless force=True
    keys_tool = mcp._tool_manager._tools["press_keys"]
    with (
        patch("ghosthand.mcp.tools.get_foreground_window_info", return_value=vp_win),
        patch.object(rt.keyboard, "press_chord", return_value=["ctrl", "s"]) as mock_chord,
        patch.object(rt, "choreograph_shortcut"),
        patch.object(rt.visual_fx, "begin_activity", return_value=False),
        patch.object(rt.visual_fx, "end_activity"),
    ):
        blocked = json.loads(keys_tool.fn(keys="ctrl+s"))
        assert blocked["ok"] is False
        assert blocked["error"] == "media_stream_save_warning"
        mock_chord.assert_not_called()

        forced = json.loads(keys_tool.fn(keys="ctrl+s", force=True))
        assert forced["ok"] is True
        mock_chord.assert_called_once_with("ctrl+s", hold_ms=25)
