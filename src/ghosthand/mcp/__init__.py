"""Universal Model Context Protocol (MCP) server, tools, profiles, resources, and prompts."""

from __future__ import annotations

from ghosthand.mcp.profiles import COMPACT_TOOL_NAMES, FULL_TOOL_NAMES, tools_for_profile
from ghosthand.mcp.server import GhostHandRuntime, build_mcp_server, serve

__all__ = [
    "COMPACT_TOOL_NAMES",
    "FULL_TOOL_NAMES",
    "GhostHandRuntime",
    "build_mcp_server",
    "serve",
    "tools_for_profile",
]
