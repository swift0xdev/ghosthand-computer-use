"""Unit tests for v0.4 audit upgrades: HumanTakeoverGuardian, content_only, act_batch, inspect_element, hover."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from ghosthand.config import GhostHandConfig
from ghosthand.mcp.server import build_mcp_server
from ghosthand.policy.guardian import HumanTakeoverError, HumanTakeoverGuardian
from ghosthand.types import Point, Rect, UIElement, UIStateSnapshot
from ghosthand.uia.patterns import read_element_text_pattern
from ghosthand.uia.pruner import format_ui_tree_text, prune_uia_nodes
from ghosthand.uia.walker import RawUIANode


def test_human_takeover_guardian_cursor_drift_and_resume() -> None:
    g = HumanTakeoverGuardian(enabled=True, cursor_drift_px=50, grace_window_ms=100)
    g.mark_agent_action(Point(x=200, y=200))

    # Inside grace window -> ignored
    g.check_takeover(
        observed_pos=Point(x=400, y=400),
        observed_input_tick=0,
        now_wall_ms=int(time.time() * 1000) + 10,
    )

    # Outside grace window + large cursor move -> yields
    with pytest.raises(HumanTakeoverError):
        g.check_takeover(
            observed_pos=Point(x=350, y=200),
            observed_input_tick=0,
            now_wall_ms=int(time.time() * 1000) + 600,
        )
    assert g.is_paused is True
    g.resume()
    assert g.is_paused is False


def test_content_only_strips_browser_chrome_and_folds_overflow() -> None:
    ref = Rect(left=0, top=0, right=1280, bottom=800)
    raw = [
        RawUIANode(1, None, 0, "Edge", "Window", "", "Chrome_WidgetWin_1", None, ref, True, False, False, (), 1, ()),
        RawUIANode(2, 1, 1, "Address and search bar", "Edit", "url", "", None, Rect(left=100, top=40, right=900, bottom=70), True, False, False, ("Value",), 1, ()),
        RawUIANode(3, 1, 1, "Back", "Button", "back", "", None, Rect(left=10, top=40, right=40, bottom=70), True, False, False, ("Invoke",), 1, ()),
        RawUIANode(4, 1, 1, "Checkout", "Button", "chk", "", None, Rect(left=500, top=400, right=650, bottom=440), True, False, False, ("Invoke",), 1, ()),
    ]
    pruned = prune_uia_nodes(raw, reference_bounds=ref, content_only=True)
    assert [e.name for e in pruned] == ["Edge", "Checkout"]

    txt = format_ui_tree_text(pruned, max_lines=1)
    assert "1 more elements folded, 1 interactive" in txt


def test_read_element_text_pattern_blocks_password() -> None:
    pwd = UIElement(
        element_id="e1",
        som_id=1,
        name="Secret",
        control_type="Edit",
        bounds=Rect(left=0, top=0, right=100, bottom=30),
        center=Point(x=50, y=15),
        is_password=True,
        is_interactive=True,
    )
    txt, method = read_element_text_pattern(pwd)
    assert txt == "***" and method == "redacted.password"


async def test_act_batch_and_inspect_element_mcp_tools(tmp_path: Path) -> None:
    cfg = GhostHandConfig(profile="full")
    cfg.policy.dry_run = True
    cfg.session.directory = tmp_path
    srv, rt = build_mcp_server(cfg, manage_background=False)
    try:
        ref = Rect(left=0, top=0, right=1000, bottom=1000)
        el1 = UIElement(
            element_id="e1", som_id=1, name="Email", control_type="Edit",
            bounds=Rect(left=100, top=100, right=400, bottom=140), center=Point(x=250, y=120),
            is_interactive=True, patterns=("Value",),
        )
        el2 = UIElement(
            element_id="e2", som_id=2, name="Done", control_type="Button",
            bounds=Rect(left=100, top=200, right=220, bottom=240), center=Point(x=160, y=220),
            is_interactive=True, patterns=("Invoke",), parent_id="e1",
        )
        s1 = UIStateSnapshot(state_id=rt.store.next_state_id(), timestamp_ms=int(time.time() * 1000), reference_bounds=ref, elements=(el1,))
        rt.store.record(s1)
        rt.observer.observe = lambda **_: rt.store.record(
            UIStateSnapshot(state_id=rt.store.next_state_id(), timestamp_ms=int(time.time() * 1000), reference_bounds=ref, elements=(el1, el2))
        )  # type: ignore[method-assign]

        batch_res = await srv.call_tool(
            "act_batch",
            {
                "state_id": "st_0001",
                "steps": [
                    {"op": "click", "element_id": "e1"},
                    {"op": "type_text", "text": "dev@example.com"},
                    {"op": "press_keys", "keys": "enter"},
                ],
            },
        )
        payload = json.loads(batch_res.content[0].text)
        assert payload["ok"] is True
        assert payload["state_id_before"] == "st_0001"
        assert payload["state_id_after"] == "st_0002"
        assert "+1 / -0 / ~0" in payload["diff_summary"]

        insp_res = await srv.call_tool("inspect_element", {"element_id": "e1", "state_id": "st_0002"})
        insp_payload = json.loads(insp_res.content[0].text)
        assert insp_payload["ok"] is True
        assert insp_payload["children_count"] == 1
    finally:
        rt.stop_background()
