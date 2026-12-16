"""End-to-end MCP stdio subprocess integration test (JSON-RPC handshake, tools, resources, prompts)."""

from __future__ import annotations

import json
import sys

import pytest
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client


@pytest.mark.integration
async def test_mcp_stdio_roundtrip() -> None:
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "ghosthand", "serve", "--transport", "stdio", "--profile", "full", "--dry-run"],
    )
    async with stdio_client(params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            init_res = await session.initialize()
            assert init_res.server_info.name == "ghosthand-computer-use"

            tools_res = await session.list_tools()
            tool_names = {t.name for t in tools_res.tools}
            assert "observe_desktop" in tool_names
            assert "click" in tool_names
            assert "cdp_action" in tool_names
            assert "run_workflow" in tool_names
            assert "zoom_region" in tool_names
            assert "background_click" in tool_names
            assert "app_action" in tool_names
            assert "click_text" in tool_names
            assert "launch_app" in tool_names
            assert "snap_window" in tool_names
            assert "act_batch" in tool_names
            assert "inspect_element" in tool_names
            assert "hover" in tool_names
            assert "read_element_text" in tool_names
            assert len(tool_names) == 44

            resources_res = await session.list_resources()
            res_uris = {str(r.uri) for r in resources_res.resources}
            assert "ghosthand://policy" in res_uris

            policy_res = await session.read_resource("ghosthand://policy")
            policy_data = json.loads(policy_res.contents[0].text)
            assert policy_data["policy"]["dry_run"] is True

            prompts_res = await session.list_prompts()
            prompt_names = {p.name for p in prompts_res.prompts}
            assert "desktop_operator" in prompt_names

            win_res = await session.call_tool("list_windows", {})
            assert not win_res.is_error
            win_payload = json.loads(win_res.content[0].text)
            assert win_payload["ok"] is True

            obs_res = await session.call_tool(
                "observe_desktop",
                {"include_screenshot": False, "include_ocr": False, "max_depth": 4},
            )
            assert not obs_res.is_error
            obs_payload = json.loads(obs_res.content[0].text)
            assert obs_payload["ok"] is True
            assert obs_payload["state_id"].startswith("st_")
            assert obs_payload["elements_count"] >= 1
