"""Adaptive MCP tool profiles (`compact` vs `full`) for diverse AI harnesses."""

from __future__ import annotations

from typing import Literal

ToolProfile = Literal["compact", "full"]

COMPACT_TOOL_NAMES: frozenset[str] = frozenset(
    {
        "observe_desktop",
        "list_windows",
        "focus_window",
        "click",
        "click_text",
        "act_batch",
        "type_text",
        "press_keys",
        "scroll",
        "wait_for_idle",
        "launch_app",
    }
)

FULL_TOOL_NAMES: frozenset[str] = COMPACT_TOOL_NAMES | frozenset(
    {
        "search_ui_elements",
        "drag",
        "execute_uia_action",
        "read_ocr",
        "manage_window",
        "clipboard_get",
        "clipboard_set",
        "list_monitors",
        "cdp_list_targets",
        "cdp_action",
        "diff_last_states",
        "set_policy_scope",
        "get_policy_status",
        "reset_killswitch",
        "toggle_debug_hud",
        "get_recent_events",
        "list_virtual_desktops",
        "get_session_stats",
        "wait_for_element",
        "run_workflow",
        "zoom_region",
        "find_visual_template",
        "background_click",
        "background_type",
        "background_key",
        "cdp_tabs",
        "cdp_diagnostics",
        "cdp_wait_selector",
        "app_action",
        "snap_window",
        "inspect_element",
        "hover",
        "read_element_text",
    }
)


def tools_for_profile(profile: ToolProfile) -> frozenset[str]:
    return COMPACT_TOOL_NAMES if profile == "compact" else FULL_TOOL_NAMES
