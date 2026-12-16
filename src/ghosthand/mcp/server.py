"""MCPServer factory and stdio / Streamable HTTP transport runner."""

from __future__ import annotations

import logging
import os
import sys
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator

from mcp.server.mcpserver import MCPServer

from ghosthand import __version__
from ghosthand.config import GhostHandConfig
from ghosthand.errors import PolicyBlockedError
from ghosthand.mcp.resources import register_resources_and_prompts
from ghosthand.mcp.tools import GhostHandRuntime, register_tools


def configure_stderr_logging(level: int = logging.WARNING) -> None:
    """Route all Python logging strictly to stderr so MCP stdio JSON-RPC on stdout stays clean."""
    root = logging.getLogger()
    root.handlers.clear()
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("[%(levelname)s] %(name)s: %(message)s"))
    root.addHandler(handler)
    root.setLevel(level)


def build_mcp_server(
    config: GhostHandConfig | None = None,
    *,
    runtime: GhostHandRuntime | None = None,
    manage_background: bool = True,
) -> tuple[MCPServer, GhostHandRuntime]:
    cfg = config or GhostHandConfig.from_env()
    rt = runtime or GhostHandRuntime.create(cfg)

    @asynccontextmanager
    async def _lifespan(_srv: MCPServer) -> AsyncIterator[None]:
        if manage_background:
            rt.start_background()
        try:
            yield
        finally:
            if manage_background:
                rt.stop_background()

    server = MCPServer(
        name="ghosthand-computer-use",
        title="GhostHand Windows Computer Use",
        description=(
            "Native Windows Computer-Use MCP server with COM UI Automation, "
            "Set-of-Mark vision, offline WinRT OCR, Chrome CDP bridge, and policy controls."
        ),
        instructions=(
            "GhostHand native Windows Computer-Use MCP server. "
            "Call list_windows first (never assume Chrome is installed). "
            "Use app_action(app_id='browser', action='navigate', params={'url': 'https://...'}) for reliable URL navigation without omnibox autocomplete hijacks. "
            "Use observe_desktop(include_screenshot=False, content_only=True) for fast UIA grounding, act_batch for multi-step speed, and prefer_uia=False if a UIA click does not trigger a JS widget. "
            "Full bundled operator skills are available at resources ghosthand://skills/ghosthand-browser-mastery, ghosthand://skills/ghosthand-speed-and-precision, and ghosthand://skills/ghosthand-error-recovery-and-safety."
        ),
        version=__version__,
        log_level="WARNING",
        lifespan=_lifespan,
    )
    register_tools(server, rt)
    register_resources_and_prompts(server, rt)
    return server, rt


def serve(config: GhostHandConfig | None = None) -> None:
    cfg = config or GhostHandConfig.from_env()
    configure_stderr_logging(logging.WARNING)
    if cfg.transport == "streamable-http":
        host_norm = cfg.host.strip().lower()
        allow_remote = os.getenv("GHOSTHAND_ALLOW_REMOTE_HTTP", "").lower() in ("1", "true", "yes")
        if host_norm not in ("127.0.0.1", "localhost", "::1") and not allow_remote:
            raise PolicyBlockedError(
                f"Refusing to bind unauthenticated MCP streamable-http server to '{cfg.host}'",
                hint="Bind to 127.0.0.1/localhost or explicitly set GHOSTHAND_ALLOW_REMOTE_HTTP=1 behind an authenticated reverse proxy.",
            )
        server, _ = build_mcp_server(cfg)
        server.run(transport="streamable-http", host=cfg.host, port=cfg.port)
    else:
        server, _ = build_mcp_server(cfg)
        server.run(transport="stdio")
