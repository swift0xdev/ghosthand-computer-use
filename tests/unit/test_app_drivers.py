"""Unit tests for GhostHand Native App Drivers in dry-run mode."""

from __future__ import annotations

from pathlib import Path

import pytest

from ghosthand.apps import create_default_registry
from ghosthand.config import GhostHandConfig
from ghosthand.errors import GhostHandError
from ghosthand.mcp.tools import GhostHandRuntime


def test_default_app_drivers_dry_run_actions(tmp_path: Path) -> None:
    cfg = GhostHandConfig()
    cfg.policy.dry_run = True
    cfg.session.directory = tmp_path
    rt = GhostHandRuntime.create(cfg)
    try:
        reg = create_default_registry()
        assert len(reg.list_drivers()) == 5

        r_vscode = reg.get("vscode").execute("run_command", {"command": "Format Document"}, rt)
        assert r_vscode.ok and r_vscode.method == "dry_run"

        r_browser = reg.get("browser").execute("navigate", {"url": "https://example.com"}, rt)
        assert r_browser.ok

        r_term = reg.get("terminal").execute("run_command", {"command": "echo hi"}, rt)
        assert r_term.ok

        r_exp = reg.get("explorer").execute("navigate_path", {"path": str(tmp_path)}, rt)
        assert r_exp.ok

        r_set = reg.get("settings").execute("open_page", {"page": "display"}, rt)
        assert r_set.ok and r_set.details["uri"] == "ms-settings:display"

        with pytest.raises(GhostHandError):
            reg.get("unknown_app")
    finally:
        rt.stop_background()
