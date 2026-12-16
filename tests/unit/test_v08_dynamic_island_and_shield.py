"""Unit & regression tests for GhostHand v0.8: Luxury Dynamic Island STOP HUD, Cursor Hiding & HumanInputShield."""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

from ghosthand.config import GhostHandConfig
from ghosthand.mcp.server import build_mcp_server
from ghosthand.overlay.input_shield import (
    HumanInputShield,
    SystemCursorHider,
    evaluate_keyboard_hook_event,
    evaluate_mouse_hook_event,
    restore_system_cursors,
)
from ghosthand.overlay.visual_fx import (
    VisualFXOverlay,
    get_fx_palette,
    render_dynamic_island_hud,
)
from ghosthand.types import Rect, WindowInfo
from ghosthand.win32 import api


def test_dynamic_island_hud_renderer_and_stop_button_bounds() -> None:
    palette = get_fx_palette("arctic_frost")
    for hovered, flash in ((False, 0.0), (True, 0.0), (False, 0.85)):
        img, stop_rect = render_dynamic_island_hud(
            status_text="Click Search" if flash == 0.0 else "Input Locked  •  Click STOP",
            phase=2.4,
            palette=palette,
            dpi_scale=1.5,
            latency_ms=112.0,
            stop_hovered=hovered,
            locked_flash=flash,
            input_locked=True,
        )
        assert img.mode == "RGBA"
        assert img.width > 400 and img.height > 60
        assert not stop_rect.is_empty()
        assert 0 <= stop_rect.left < stop_rect.right <= img.width
        assert 0 <= stop_rect.top < stop_rect.bottom <= img.height
        # Ensure premultiplied BGRA export for UpdateLayeredWindow succeeds
        raw = img.convert("RGBa").tobytes("raw", "BGRa")
        assert len(raw) == img.width * img.height * 4
        # STOP button center must be opaque with warm crimson tint (bright vivid red on hover/flash)
        r, g, b, a = img.getpixel((stop_rect.center_x, stop_rect.center_y))  # type: ignore[misc]
        assert a > 220 and r > b
        if hovered:
            assert r > 190


def test_mouse_hook_decision_engine_blocks_human_except_stop_and_allows_agent() -> None:
    stop_rect = Rect(left=1100, top=20, right=1220, bottom=64)

    # 1. GhostHand's own tagged SendInput passes straight through
    dec, _ = evaluate_mouse_hook_event(
        msg=api.WM_LBUTTONDOWN,
        x=500,
        y=500,
        flags=0,
        extra_info=api.GHOSTHAND_INPUT_TAG,
        stop_rect=stop_rect,
        agent_moving=True,
    )
    assert dec == "allow"

    # 2. Physical human click outside STOP is blocked with HUD feedback
    dec, hov = evaluate_mouse_hook_event(
        msg=api.WM_LBUTTONDOWN,
        x=500,
        y=500,
        flags=0,
        extra_info=0,
        stop_rect=stop_rect,
        agent_moving=False,
    )
    assert dec == "block_feedback"
    assert hov is False

    # 3. Physical human wheel scroll is blocked with HUD feedback
    dec, _ = evaluate_mouse_hook_event(
        msg=api.WM_MOUSEWHEEL,
        x=500,
        y=500,
        flags=0,
        extra_info=0,
        stop_rect=stop_rect,
        agent_moving=False,
    )
    assert dec == "block_feedback"

    # 4. Physical human move is blocked while GhostHand is mid-glide (zero jitter), allowed otherwise to reach STOP
    dec_mid, _ = evaluate_mouse_hook_event(
        msg=api.WM_MOUSEMOVE,
        x=1150,
        y=40,
        flags=0,
        extra_info=0,
        stop_rect=stop_rect,
        agent_moving=True,
    )
    assert dec_mid == "block"

    dec_aim, hov_aim = evaluate_mouse_hook_event(
        msg=api.WM_MOUSEMOVE,
        x=1150,
        y=40,
        flags=0,
        extra_info=0,
        stop_rect=stop_rect,
        agent_moving=False,
    )
    assert dec_aim == "allow"
    assert hov_aim is True

    # 5. Physical human click ON the STOP button triggers immediate STOP!
    dec_stop, hov_stop = evaluate_mouse_hook_event(
        msg=api.WM_LBUTTONDOWN,
        x=1150,
        y=40,
        flags=0,
        extra_info=0,
        stop_rect=stop_rect,
        agent_moving=False,
    )
    assert dec_stop == "stop"
    assert hov_stop is True


def test_keyboard_hook_decision_engine_blocks_human_allows_agent_and_escapes() -> None:
    # 1. Agent's own tagged key passes through
    dec, _ = evaluate_keyboard_hook_event(
        msg=api.WM_KEYDOWN,
        vk_code=0x41,
        flags=0,
        extra_info=api.GHOSTHAND_INPUT_TAG,
        ctrl_down=False,
        alt_down=False,
        shift_down=False,
        now=10.0,
        last_esc_ts=0.0,
    )
    assert dec == "allow"

    # 2. Human typing is blocked
    dec, _ = evaluate_keyboard_hook_event(
        msg=api.WM_KEYDOWN,
        vk_code=0x41,
        flags=0,
        extra_info=0,
        ctrl_down=False,
        alt_down=False,
        shift_down=False,
        now=10.0,
        last_esc_ts=0.0,
    )
    assert dec == "block_feedback"

    # 3. Modifier key-ups always pass through so keys never stick
    dec_up, _ = evaluate_keyboard_hook_event(
        msg=api.WM_KEYUP,
        vk_code=0x11,
        flags=0,
        extra_info=0,
        ctrl_down=False,
        alt_down=False,
        shift_down=False,
        now=10.0,
        last_esc_ts=0.0,
    )
    assert dec_up == "allow"

    # 4. Double-tap Esc triggers STOP
    dec_e1, ts1 = evaluate_keyboard_hook_event(
        msg=api.WM_KEYDOWN,
        vk_code=0x1B,
        flags=0,
        extra_info=0,
        ctrl_down=False,
        alt_down=False,
        shift_down=False,
        now=10.0,
        last_esc_ts=0.0,
    )
    assert dec_e1 == "block_feedback"
    assert ts1 == 10.0

    dec_e2, _ = evaluate_keyboard_hook_event(
        msg=api.WM_KEYDOWN,
        vk_code=0x1B,
        flags=0,
        extra_info=0,
        ctrl_down=False,
        alt_down=False,
        shift_down=False,
        now=10.25,
        last_esc_ts=ts1,
    )
    assert dec_e2 == "stop"

    # 5. Ctrl+Alt+Shift+K triggers STOP
    dec_k, _ = evaluate_keyboard_hook_event(
        msg=api.WM_KEYDOWN,
        vk_code=0x4B,
        flags=0,
        extra_info=0,
        ctrl_down=True,
        alt_down=True,
        shift_down=True,
        now=12.0,
        last_esc_ts=0.0,
    )
    assert dec_k == "stop"


def test_cursor_hider_headless_guard_and_stop_trips_killswitch_and_batch_manage_window() -> None:
    hider = SystemCursorHider(skip_headless=True)
    shield = HumanInputShield(skip_headless=True)
    with patch("ghosthand.overlay.input_shield.get_current_desktop_name", return_value="exebox-headless"):
        assert hider.hide() is False
        assert shield.start() is False

    with patch.object(api.user32, "SystemParametersInfoW", return_value=1) as mock_spi:
        assert restore_system_cursors(force=True) is True
        mock_spi.assert_called_once_with(api.SPI_SETCURSORS, 0, None, 0)

    # Verify default seamless continuity timeout is >= 15s and STOP trips KillSwitch (non-hardware)
    cfg = GhostHandConfig(profile="full")
    assert cfg.visual_fx.idle_timeout_s >= 15.0
    assert cfg.visual_fx.hide_system_cursor is True
    assert cfg.visual_fx.lock_human_input is True

    mcp, rt = build_mcp_server(cfg, manage_background=False)
    batch_tool = mcp._tool_manager._tools["act_batch"]

    win = WindowInfo(
        hwnd=5555,
        pid=100,
        tid=200,
        title="Antigravity",
        class_name="Chrome_WidgetWin_1",
        process_name="Antigravity.exe",
        executable_path="C:\\Antigravity.exe",
        bounds=Rect(left=0, top=0, right=1920, bottom=1080),
        client_bounds=Rect(left=0, top=0, right=1920, bottom=1080),
        is_visible=True,
        is_minimized=False,
        is_maximized=False,
        is_foreground=True,
        is_cloaked=False,
        z_order=1,
        dpi=144,
    )
    with (
        patch("ghosthand.mcp.tools.get_foreground_window_info", return_value=win),
        patch("ghosthand.mcp.tools.get_window_info", return_value=win),
        patch("ghosthand.mcp.tools.minimize_window", return_value=True) as mock_min,
        patch("ghosthand.mcp.tools.maximize_window", return_value=True) as mock_max,
        patch.object(rt.visual_fx, "begin_activity", return_value=False),
        patch.object(rt.visual_fx, "end_activity"),
    ):
        res = json.loads(
            batch_tool.fn(
                steps=[
                    {"op": "manage_window", "hwnd": 5555, "operation": "minimize"},
                    {"op": "manage_window", "hwnd": 5555, "operation": "maximize"},
                ],
                reobserve=False,
            )
        )
        assert res["ok"] is True
        mock_min.assert_called_once_with(5555)
        mock_max.assert_called_once_with(5555)

    # Triggering HUD STOP immediately trips KillSwitch & restores cursor cleanly
    with patch.object(rt.visual_fx._cursor_hider, "restore") as mock_restore:
        rt.visual_fx._handle_user_stop("Stopped by user via GhostHand HUD STOP button")
        assert rt.killswitch.is_tripped is True
        assert rt.killswitch.is_hardware_tripped is False
        assert "STOP button" in rt.killswitch.reason
        mock_restore.assert_called_once()

    # Check VisualFXOverlay standalone callback wiring
    called: list[str] = []
    fx = VisualFXOverlay(on_stop_requested=lambda r: called.append(r), skip_headless=True)
    fx._handle_user_stop("test stop")
    assert called == ["test stop"]
    assert isinstance(MagicMock(), MagicMock)
