"""Unit tests for MCP compact vs full tool profiles and server registration."""

from __future__ import annotations

from pathlib import Path

from ghosthand.config import GhostHandConfig
from ghosthand.mcp.profiles import COMPACT_TOOL_NAMES, FULL_TOOL_NAMES
from ghosthand.mcp.server import build_mcp_server


async def test_compact_and_full_profiles_register_expected_tools(tmp_path: Path) -> None:
    cfg_compact = GhostHandConfig(profile="compact")
    cfg_compact.session.directory = tmp_path
    srv_compact, rt_compact = build_mcp_server(cfg_compact, manage_background=False)
    try:
        tools_compact = await srv_compact.list_tools()
        names_compact = {t.name for t in tools_compact}
        assert names_compact == set(COMPACT_TOOL_NAMES)
        assert len(names_compact) == 11
    finally:
        rt_compact.stop_background()

    cfg_full = GhostHandConfig(profile="full")
    cfg_full.session.directory = tmp_path
    srv_full, rt_full = build_mcp_server(cfg_full, manage_background=False)
    try:
        tools_full = await srv_full.list_tools()
        names_full = {t.name for t in tools_full}
        assert names_full == set(FULL_TOOL_NAMES)
        assert len(names_full) == 44
    finally:
        rt_full.stop_background()
