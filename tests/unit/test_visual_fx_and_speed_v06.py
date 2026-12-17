"""Regression & unit tests for GhostHand v0.6: COM UIA fix, 2x speedups, smooth input, and VisualFX overlay."""

from __future__ import annotations

import json
import time
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from ghosthand.cdp import discovery as cdp_discovery
from ghosthand.config import GhostHandConfig
from ghosthand.input import mouse as mouse_mod
from ghosthand.input.mouse import MouseController, _ease_out_cubic, _minimum_jerk_ease
from ghosthand.mcp.server import build_mcp_server
from ghosthand.overlay.visual_fx import (
    VisualFXOverlay,
    VisualFXTheme,
    _ClickRipple,
    _ScrollPulse,
    get_fx_palette,
    render_cursor_fx_surface,
    render_frost_border_strip,
)
from ghosthand.types import CDPTargetInfo, Point, Rect
from ghosthand.uia.com import (
    UIA_INVOKE_PATTERN_ID,
    UIA_RANGE_VALUE_VALUE_PROPERTY_ID,
    UIA_RUNTIME_ID_PROPERTY_ID,
    UIA_TOGGLE_PATTERN_ID,
    UIA_TOGGLE_STATE_PROPERTY_ID,
    UIA_VALUE_PATTERN_ID,
    UIA_VALUE_VALUE_PROPERTY_ID,
)
from ghosthand.uia.walker import _detect_patterns, _extract_value, _safe_runtime_id


class _NullComPointer:
    """Simulates a comtypes NULL POINTER(IUnknown): `is not None` is True, `bool(x)` is False."""

    def __bool__(self) -> bool:
        return False


class _ValidComPointer:
    """Simulates a non-NULL comtypes COM interface pointer."""

    def __bool__(self) -> bool:
        return True


def test_uia_detect_patterns_rejects_null_com_pointers() -> None:
    el = MagicMock()

    def _get_cached(pid: int) -> Any:
        if pid in (UIA_INVOKE_PATTERN_ID, UIA_VALUE_PATTERN_ID):
            return _ValidComPointer()
        return _NullComPointer()

    el.GetCachedPattern.side_effect = _get_cached
    patterns = _detect_patterns(el)
    assert patterns == ("Invoke", "Value")


def test_uia_safe_runtime_id_prefers_cached_property_without_rpc() -> None:
    el = MagicMock()
    el.GetCachedPropertyValue.return_value = (42, 1001, 7)
    el.GetRuntimeId.side_effect = AssertionError("Uncached GetRuntimeId RPC should not be called when cached value exists")

    rid = _safe_runtime_id(el)
    assert rid == (42, 1001, 7)
    el.GetCachedPropertyValue.assert_called_once_with(UIA_RUNTIME_ID_PROPERTY_ID)


def test_uia_extract_value_ignores_com_notsupported_sentinels() -> None:
    sentinel = object()
    el = MagicMock()

    def _prop(pid: int) -> Any:
        if pid == UIA_VALUE_VALUE_PROPERTY_ID:
            return sentinel
        if pid == UIA_TOGGLE_STATE_PROPERTY_ID:
            return True  # bool must not map to "on"
        if pid == UIA_RANGE_VALUE_VALUE_PROPERTY_ID:
            return sentinel
        return None

    el.GetCachedPropertyValue.side_effect = _prop
    assert _extract_value(el, ("Value", "Toggle", "RangeValue")) is None

    # Valid Toggle integer should map cleanly
    el2 = MagicMock()
    el2.GetCachedPropertyValue.side_effect = lambda pid: 1 if pid == UIA_TOGGLE_STATE_PROPERTY_ID else None
    assert _extract_value(el2, ("Toggle",)) == "on"
    assert _detect_patterns(MagicMock(GetCachedPattern=lambda pid: _ValidComPointer() if pid == UIA_TOGGLE_PATTERN_ID else _NullComPointer())) == ("Toggle",)


def test_minimum_jerk_and_cubic_easing_curves() -> None:
    assert _minimum_jerk_ease(0.0) == pytest.approx(0.0)
    assert _minimum_jerk_ease(0.5) == pytest.approx(0.5)
    assert _minimum_jerk_ease(1.0) == pytest.approx(1.0)
    samples = [_minimum_jerk_ease(i / 20.0) for i in range(21)]
    assert all(samples[i] <= samples[i + 1] for i in range(20))

    assert _ease_out_cubic(0.0) == pytest.approx(0.0)
    assert _ease_out_cubic(1.0) == pytest.approx(1.0)
    assert _ease_out_cubic(0.5) > 0.5  # fast start, soft landing


def test_mouse_bezier_move_click_and_smooth_scroll_hooks() -> None:
    mc = MouseController()
    moves: list[tuple[int, int]] = []
    clicks: list[tuple[int, int, str]] = []
    scrolls: list[tuple[int, int, str]] = []
    mc.set_visual_hooks(
        on_move=lambda x, y: moves.append((x, y)),
        on_click=lambda x, y, btn: clicks.append((x, y, btn)),
        on_scroll=lambda x, y, d: scrolls.append((x, y, d)),
    )

    sent_batches: list[list[tuple[int, int, int, int]]] = []
    vscreen = Rect(left=0, top=0, right=1920, bottom=1080)
    clock = [0.0]

    def _fake_perf_counter() -> float:
        return clock[0]

    def _fake_sleep_until(deadline: float) -> None:
        clock[0] = max(clock[0], deadline)

    with (
        patch.object(mouse_mod, "ensure_dpi_awareness"),
        patch.object(mouse_mod, "get_virtual_screen_rect", return_value=vscreen),
        patch.object(mc, "get_cursor_pos", return_value=Point(x=100, y=100)),
        patch.object(mouse_mod, "_send_mouse_inputs", side_effect=lambda evs: sent_batches.append(list(evs))),
        patch.object(mouse_mod, "sleep_until", side_effect=_fake_sleep_until),
        patch.object(mouse_mod.time, "perf_counter", side_effect=_fake_perf_counter),
        patch.object(time, "sleep"),
    ):
        mc.click(900, 500, button="left", smooth=True, duration_ms=140)
        assert len(moves) >= 8
        assert moves[-1] == (900, 500)
        assert clicks == [(900, 500, "left")]

        sent_batches.clear()
        mc.scroll(delta_y=-5, smooth=True, duration_ms=150)
        assert scrolls == [(100, 100, "down")]
        # Verify smooth scroll splits into multiple wheel ticks whose signed sum equals exactly -600
        assert len(sent_batches) >= 4
        signed_sum = 0
        for batch in sent_batches:
            for _dx, _dy, data, _flags in batch:
                signed = data - 0x100000000 if data >= 0x80000000 else data
                signed_sum += signed
        assert signed_sum == -600


@pytest.mark.parametrize("theme", ["arctic_frost", "neon_cyan", "obsidian_pulse"])
def test_visual_fx_border_and_cursor_renderers_all_themes(theme: VisualFXTheme) -> None:
    palette = get_fx_palette(theme)

    # 1. All 4 frost border strips including top frosted-glass status pill
    for orient, w, h in (("top", 1280, 56), ("bottom", 1280, 26), ("left", 26, 720), ("right", 26, 720)):
        img = render_frost_border_strip(
            orient,  # type: ignore[arg-type]
            w,
            h,
            phase=1.25,
            palette=palette,
            status_text="Clicking Search" if orient == "top" else None,
        )
        assert img.mode == "RGBA"
        assert img.size == (w, h)
        # Ensure premultiplied BGRA export succeeds for Win32 UpdateLayeredWindow
        bgra = img.convert("RGBa").tobytes("raw", "BGRa")
        assert len(bgra) == w * h * 4
        # Ensure non-transparent frost pixels exist along the active edge
        alpha_band = img.getchannel("A")
        assert alpha_band.getextrema()[1] > 180

    # 2. Cursor aura + bold obsidian pointer + comet trail + ripple + scroll chevron + badge
    now = 10.0
    cur_img = render_cursor_fx_surface(
        size=260,
        cursor_x=600,
        cursor_y=400,
        trail_points=[(560, 385, 9.85), (580, 392, 9.92), (600, 400, 9.99)],
        ripples=[_ClickRipple(x=600, y=400, started_at=9.88, button="left")],
        scroll_pulse=_ScrollPulse(x=600, y=400, direction="down", started_at=9.90),
        action_badge="CLICK",
        now=now,
        phase=2.1,
        palette=palette,
    )
    assert cur_img.mode == "RGBA"
    assert cur_img.size == (260, 260)
    # Center-adjacent obsidian pointer body should be opaque
    alpha_at_body = cur_img.getpixel((135, 140))[3]  # type: ignore[index]
    assert alpha_at_body > 200


def test_visual_fx_overlay_state_and_headless_guard() -> None:
    fx = VisualFXOverlay(theme="arctic_frost", idle_timeout_s=2.5, skip_headless=True)
    fx.set_theme("neon_cyan")
    assert fx.theme == "neon_cyan"
    fx.set_action_label("Scrolling GitHub")
    fx.record_cursor_point(500, 300)
    fx.trigger_click_ripple(500, 300, "left")
    fx.trigger_scroll_pulse(500, 300, "down")

    with patch("ghosthand.overlay.visual_fx.get_current_desktop_name", return_value="exebox-headless"):
        assert fx.start() is False
        assert fx.is_running is False

    # Lazy activity lifecycle: begin_activity starts unpinned, end_activity sets cooldown
    with patch.object(fx, "start", return_value=True) as mock_start:
        assert fx.begin_activity("Click", hold_s=1.5) is True
        mock_start.assert_called_once_with(timeout_s=0.6, pinned=False)
        assert fx._active_ops == 1
        fx.end_activity(hold_s=1.5)
        assert fx._active_ops == 0
        assert fx._active_until > 0.0
    fx.stop()


def test_runtime_start_background_keeps_visual_fx_idle_until_tool_runs() -> None:
    cfg = GhostHandConfig(profile="full")
    _, rt = build_mcp_server(cfg, manage_background=False)
    with (
        patch.object(rt.events, "start"),
        patch.object(rt.killswitch, "start"),
        patch.object(rt.visual_fx, "start") as mock_fx_start,
    ):
        rt.start_background()
        mock_fx_start.assert_not_called()


def test_cdp_parallel_discovery_ttl_cache() -> None:
    fake_target = CDPTargetInfo(
        id="t1",
        title="GitHub",
        url="https://github.com",
        type="page",
        ws_url="ws://127.0.0.1:9222/devtools/page/t1",
        port=9222,
    )
    call_count = 0

    def _fake_probe(port: int, timeout_s: float) -> list[CDPTargetInfo]:
        nonlocal call_count
        call_count += 1
        return [fake_target] if port == 9222 else []

    with patch.object(cdp_discovery, "_probe_single_port", side_effect=_fake_probe):
        # Reset cache key before test
        cdp_discovery._CACHE_KEY = ()
        first = cdp_discovery.discover_cdp_targets((9222, 9223), cache_ttl_s=5.0)
        assert len(first) == 1
        assert call_count == 2

        # Second call inside TTL must hit cache without re-probing ports
        second = cdp_discovery.discover_cdp_targets((9222, 9223), cache_ttl_s=5.0)
        assert len(second) == 1
        assert call_count == 2


def test_toggle_debug_hud_supports_visual_fx_modes_and_themes() -> None:
    cfg = GhostHandConfig(profile="full")
    mcp, rt = build_mcp_server(cfg, manage_background=False)
    tool = mcp._tool_manager._tools["toggle_debug_hud"]

    with patch.object(rt.visual_fx, "start", return_value=True) as mock_start, patch.object(
        rt.visual_fx, "stop"
    ) as mock_stop:
        res_on = json.loads(tool.fn(enabled=True, mode="visual_fx", theme="neon_cyan"))
        assert res_on["ok"] is True
        assert res_on["theme"] == "neon_cyan"
        assert rt.visual_fx.theme == "neon_cyan"
        mock_start.assert_called_once()

        res_off = json.loads(tool.fn(enabled=False, mode="visual_fx"))
        assert res_off["ok"] is True
        mock_stop.assert_called_once()
