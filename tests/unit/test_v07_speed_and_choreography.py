"""Unit & regression tests for GhostHand v0.7: VisualFX v2, Spatial Cursor Choreography, and 10x Speed Engine."""

from __future__ import annotations

import json
import time
from unittest.mock import MagicMock, patch

from PIL import Image

from ghosthand.config import GhostHandConfig
from ghosthand.input.spatial_tracker import (
    ShortcutTargetResolver,
    format_keycap_label,
    normalize_shortcut,
)
from ghosthand.input.verifier import ActionVerifier
from ghosthand.mcp.server import build_mcp_server
from ghosthand.overlay.visual_fx import (
    VisualFXOverlay,
    get_fx_palette,
    render_cursor_fx_surface,
    render_frost_border_strip,
    render_target_lockon_surface,
)
from ghosthand.state.observer import DesktopObserver
from ghosthand.state.store import StateStore
from ghosthand.types import Point, Rect, UIElement, UIStateSnapshot, WindowInfo
from ghosthand.uia.walker import RawUIANode


def _sample_browser_window() -> WindowInfo:
    return WindowInfo(
        hwnd=9001,
        pid=1234,
        tid=5678,
        title="GitHub - Brave",
        class_name="Chrome_WidgetWin_1",
        process_name="brave.exe",
        executable_path="C:\\Program Files\\BraveSoftware\\Brave-Browser\\Application\\brave.exe",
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


def _mk_el(
    element_id: str,
    som_id: int,
    name: str,
    control_type: str,
    bounds: Rect,
    patterns: tuple[str, ...],
    hwnd: int,
    *,
    is_focused: bool = False,
) -> UIElement:
    return UIElement(
        element_id=element_id,
        som_id=som_id,
        name=name,
        control_type=control_type,
        bounds=bounds,
        center=Point(x=bounds.center_x, y=bounds.center_y),
        patterns=patterns,
        hwnd=hwnd,
        is_focused=is_focused,
    )


def _sample_browser_snapshot(win: WindowInfo) -> UIStateSnapshot:
    elements = (
        _mk_el("e1", 1, "Address and search bar", "Edit", Rect(left=260, top=64, right=1280, bottom=104), ("Value", "Text"), win.hwnd, is_focused=True),
        _mk_el("e2", 2, "New tab", "Button", Rect(left=800, top=10, right=844, bottom=44), ("Invoke",), win.hwnd),
        _mk_el("e3", 3, "Close", "Button", Rect(left=760, top=12, right=786, bottom=38), ("Invoke",), win.hwnd),
        _mk_el("e4", 4, "Close", "Button", Rect(left=1870, top=4, right=1918, bottom=44), ("Invoke",), win.hwnd),
        _mk_el("e5", 5, "Open quick search dialog, type / to search", "Button", Rect(left=1120, top=250, right=1320, bottom=290), ("Invoke",), win.hwnd),
    )
    return UIStateSnapshot(
        state_id="st_0001",
        timestamp_ms=int(time.time() * 1000),
        scope_hwnd=win.hwnd,
        reference_bounds=win.bounds,
        foreground_window=win,
        elements=elements,
    )


def test_shortcut_target_resolver_maps_uia_and_browser_heuristics() -> None:
    assert normalize_shortcut("Control + T") == "ctrl+t"
    assert normalize_shortcut("Shift+Ctrl+P") == "ctrl+shift+p"
    assert format_keycap_label("ctrl+t") == "CTRL + T"
    assert format_keycap_label("alt+left") == "ALT + ←"

    store = StateStore()
    win = _sample_browser_window()
    store.record(_sample_browser_snapshot(win))
    resolver = ShortcutTargetResolver(store)

    # 1. Ctrl+T resolves exact New tab button
    t_new = resolver.resolve_shortcut("ctrl+t", fg=win)
    assert t_new is not None
    assert t_new.source == "uia.shortcut_map"
    assert t_new.point == Point(x=822, y=27)

    # 2. Ctrl+L resolves exact Address and search bar
    t_addr = resolver.resolve_shortcut("ctrl+l", fg=win)
    assert t_addr is not None
    assert t_addr.point == Point(x=770, y=84)

    # 3. Ctrl+W prefers tab close button over top-right window close button
    t_close = resolver.resolve_shortcut("ctrl+w", fg=win)
    assert t_close is not None
    assert t_close.point.x < 1000

    # 4. '/' resolves GitHub quick search button
    t_search = resolver.resolve_shortcut("/", fg=win)
    assert t_search is not None
    assert t_search.point == Point(x=1220, y=270)

    # 5. Browser geometry fallback works even when StateStore has no snapshot yet
    empty_resolver = ShortcutTargetResolver(StateStore())
    t_geom = empty_resolver.resolve_shortcut("ctrl+l", fg=win)
    assert t_geom is not None
    assert t_geom.source == "browser.geometry"
    assert t_geom.bounds is not None and not t_geom.bounds.is_empty()


def test_visual_fx_v2_dpi_borders_target_lockon_and_keycap_toast() -> None:
    palette = get_fx_palette("arctic_frost")

    # 1. DPI-scaled 144 DPI (1.5x) frost border has rich visible glow deep into the strip
    top_img = render_frost_border_strip(
        "top",
        1920,
        112,
        phase=1.8,
        palette=palette,
        status_text="Click Search",
        latency_ms=118.5,
        dpi_scale=1.5,
        intensity=1.0,
        pulse_boost=0.8,
    )
    assert top_img.size == (1920, 112)
    # At y=24px inward on a 1.5x DPI screen, alpha should still be strongly visible (>75)
    alpha_24 = top_img.getpixel((960, 24))[3]  # type: ignore[index]
    assert alpha_24 > 75

    # 2. Target Lock-On corner bracket renderer
    lock_img = render_target_lockon_surface(
        240, 80, progress=0.25, palette=palette, dpi_scale=1.5, label="Search"
    )
    assert lock_img.size == (240, 80)
    assert lock_img.getchannel("A").getextrema()[1] > 200

    # 3. DPI-scaled Obsidian Cursor + Keycap Toast
    cur_img = render_cursor_fx_surface(
        size=320,
        cursor_x=960,
        cursor_y=540,
        trail_points=[(910, 520, 9.85), (960, 540, 9.98)],
        ripples=[],
        scroll_pulse=None,
        action_badge=None,
        keycap_toast="CTRL + T",
        now=10.0,
        phase=1.5,
        palette=palette,
        dpi_scale=1.5,
    )
    assert cur_img.size == (320, 320)
    assert cur_img.getchannel("A").getextrema()[1] > 240

    # 4. VisualFXOverlay state methods
    fx = VisualFXOverlay(theme="arctic_frost", show_target_box=True, border_intensity=1.2)
    fx.highlight_target(Rect(left=100, top=100, right=300, bottom=160), label="Search")
    fx.trigger_keycap_toast("CTRL + L")
    fx.set_last_latency_ms(94.2)
    fx.pulse_border()
    assert fx._target_highlight is not None
    assert fx._keycap_toast == "CTRL + L"
    assert fx._last_latency_ms == 94.2


def test_uia_click_syncs_cursor_and_press_keys_tracks_shortcut_target() -> None:
    cfg = GhostHandConfig(profile="full")
    cfg.input.verify_after_action = False
    mcp, rt = build_mcp_server(cfg, manage_background=False)
    win = _sample_browser_window()
    rt.store.record(_sample_browser_snapshot(win))

    click_tool = mcp._tool_manager._tools["click"]
    keys_tool = mcp._tool_manager._tools["press_keys"]
    scroll_tool = mcp._tool_manager._tools["scroll"]
    batch_tool = mcp._tool_manager._tools["act_batch"]

    with (
        patch("ghosthand.mcp.tools.get_foreground_window_info", return_value=win),
        patch("ghosthand.mcp.tools.get_window_info", return_value=win),
        patch("ghosthand.input.spatial_tracker.get_foreground_window_info", return_value=win),
        patch("ghosthand.mcp.tools.execute_element_pattern", return_value=(True, "uia.InvokePattern.Invoke")),
        patch.object(rt.mouse, "move_to") as mock_move,
        patch.object(rt.mouse, "scroll") as mock_scroll,
        patch.object(rt.keyboard, "press_chord", return_value=["ctrl", "t"]),
        patch.object(rt.keyboard, "press_key"),
        patch.object(rt.keyboard, "type_text", return_value="sendinput.unicode"),
        patch.object(rt.visual_fx, "begin_activity", return_value=False),
        patch.object(rt.visual_fx, "end_activity"),
        patch.object(rt.visual_fx, "highlight_target") as mock_hl,
        patch.object(rt.visual_fx, "trigger_click_ripple") as mock_rip,
        patch.object(rt.visual_fx, "trigger_keycap_toast") as mock_keycap,
    ):
        # 1. UIA Invoke click MUST glide cursor to element center + highlight bounds + ripple
        res_click = json.loads(click_tool.fn(element_id="e5", state_id="st_0001"))
        assert res_click["ok"] is True
        assert res_click["method"] == "uia.InvokePattern.Invoke"
        mock_move.assert_called()
        assert mock_move.call_args[0][:2] == (1220, 270)
        mock_hl.assert_called()
        mock_rip.assert_called_once_with(1220, 270, "left")

        # 2. press_keys("ctrl+t") glides cursor to New tab button + shows CTRL + T keycap toast
        mock_move.reset_mock()
        res_key = json.loads(keys_tool.fn(keys="ctrl+t"))
        assert res_key["ok"] is True
        mock_keycap.assert_any_call("CTRL + T")
        mock_move.assert_called()
        assert mock_move.call_args[0][:2] == (822, 27)

        # 3. scroll accepts delta_y alias cleanly
        res_scr = json.loads(scroll_tool.fn(delta_y=-6))
        assert res_scr["ok"] is True
        assert "Scrolled down by 6" in res_scr["message"]
        mock_scroll.assert_called_once()
        assert mock_scroll.call_args.kwargs["delta_y"] == -6

        # 4. act_batch supports hover, scroll, navigate, wait_ms and blocks javascript: URL
        res_batch = json.loads(
            batch_tool.fn(
                steps=[
                    {"op": "hover", "x": 500, "y": 500},
                    {"op": "scroll", "direction": "down", "amount": 5},
                    {"op": "navigate", "url": "https://github.com/explore"},
                    {"op": "wait_ms", "ms": 1},
                ],
                reobserve=False,
            )
        )
        assert res_batch["ok"] is True
        assert len(res_batch["details"]["executed_steps"]) == 4

        res_bad = json.loads(
            batch_tool.fn(steps=[{"op": "navigate", "url": "javascript:alert(1)"}], reobserve=False)
        )
        assert res_bad["ok"] is False


def test_event_driven_early_exit_verifier_and_uia_fast_cache() -> None:
    # 1. Early-exit verifier finishes rapidly when WinEvent arrives immediately
    fake_cap = MagicMock()
    fake_events = MagicMock()
    fake_events.is_running = True
    fake_events.events_since.return_value = [object()]
    fake_events.latest_timestamp_ms.return_value = int(time.time() * 1000) - 500

    verifier = ActionVerifier(fake_cap, fake_events)
    t0 = time.perf_counter()
    outcome = verifier.verify_after_action(
        baseline_image=Image.new("RGB", (64, 64), (0, 0, 0)),
        baseline_ts_ms=int(time.time() * 1000) - 10,
        region=Rect(left=0, top=0, right=64, bottom=64),
        idle_wait_ms=70,
        timeout_ms=420,
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert outcome.changed is True
    assert outcome.events_observed >= 1
    assert elapsed_ms < 120.0
    # Did not waste time capturing ROI frame because WinEvent confirmed change immediately
    fake_cap.capture_rect.assert_not_called()

    # 2. DesktopObserver UIA fast-cache skips redundant COM walk when WinEvent timestamp is unchanged
    cfg = GhostHandConfig()
    store = StateStore()
    win = _sample_browser_window()
    ev_mon = MagicMock()
    ev_mon.is_running = True
    ev_mon.latest_timestamp_ms.return_value = 123456

    obs = DesktopObserver(cfg, store, MagicMock(), MagicMock(), MagicMock(), event_monitor=ev_mon)
    fake_raw_nodes = [
        RawUIANode(
            raw_id=1,
            parent_raw_id=None,
            depth=0,
            name="Search",
            control_type="Button",
            automation_id="",
            class_name="",
            value=None,
            bounds=Rect(left=100, top=100, right=200, bottom=140),
            is_enabled=True,
            is_offscreen=False,
            is_focused=False,
            patterns=("Invoke",),
            hwnd=win.hwnd,
            runtime_id=(1, 2),
            is_password=False,
        )
    ]

    with (
        patch("ghosthand.state.observer.ensure_dpi_awareness"),
        patch("ghosthand.state.observer.enumerate_monitors", return_value=[]),
        patch("ghosthand.state.observer.enumerate_windows", return_value=[win]),
        patch("ghosthand.state.observer.get_foreground_window_info", return_value=win),
        patch("ghosthand.state.observer.get_virtual_screen_rect", return_value=win.bounds),
        patch("ghosthand.state.observer.walk_uia_tree", return_value=fake_raw_nodes) as mock_walk,
    ):
        obs.observe(include_screenshot=False)
        assert mock_walk.call_count == 1
        # Second call with same WinEvent timestamp -> instant UIA cache hit!
        obs.observe(include_screenshot=False)
        assert mock_walk.call_count == 1
        # New WinEvent arrives -> cache invalidates and re-walks UIA!
        ev_mon.latest_timestamp_ms.return_value = 123999
        obs.observe(include_screenshot=False)
        assert mock_walk.call_count == 2
