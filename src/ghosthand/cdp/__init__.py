"""Chrome DevTools Protocol (CDP) discovery, AXTree, Shadow-DOM, tabs, and diagnostics."""

from __future__ import annotations

from ghosthand.cdp.client import CDPClient, parse_cdp_ax_tree
from ghosthand.cdp.discovery import discover_cdp_targets
from ghosthand.cdp.inspector import (
    CDPConsoleEntry,
    CDPDiagnosticsReport,
    CDPInspector,
    CDPNetworkEvent,
    CDPTabManager,
    build_shadow_dom_query_js,
)

__all__ = [
    "CDPClient",
    "CDPConsoleEntry",
    "CDPDiagnosticsReport",
    "CDPInspector",
    "CDPNetworkEvent",
    "CDPTabManager",
    "build_shadow_dom_query_js",
    "discover_cdp_targets",
    "parse_cdp_ax_tree",
]
