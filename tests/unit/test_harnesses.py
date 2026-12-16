"""Unit tests for MCP harness auto-configuration writers (JSON, JSONC, TOML)."""

from __future__ import annotations

import json
from pathlib import Path

from ghosthand.cli.harnesses import configure_harnesses, get_supported_harnesses


def test_configure_all_harnesses_into_temp_home(tmp_path: Path) -> None:
    specs = get_supported_harnesses(home=tmp_path)
    assert len(specs) == 11
    ids = {s.id for s in specs}
    assert {"antigravity", "opencode", "claude-code", "zcode", "freebuff", "codex", "cursor"}.issubset(ids)

    # Pre-seed OpenCode JSONC with comments and existing server
    opencode_path = next(s.config_path for s in specs if s.id == "opencode")
    opencode_path.parent.mkdir(parents=True, exist_ok=True)
    opencode_path.write_text(
        '// OpenCode user config\n{\n  "mcp": {\n    "existing": {"type": "local", "command": ["echo"]}\n  }\n}\n',
        encoding="utf-8",
    )

    # Pre-seed Codex TOML with existing server
    codex_path = next(s.config_path for s in specs if s.id == "codex")
    codex_path.parent.mkdir(parents=True, exist_ok=True)
    codex_path.write_text('[mcp_servers.other]\ncommand = "node"\nargs = ["x.js"]\n', encoding="utf-8")

    results = configure_harnesses(
        ["all"], profile="compact", mode="uvx", dry_run=False, home=tmp_path
    )
    assert len(results) == 11
    assert all(r["written"] for r in results)

    agy_path = next(s.config_path for s in specs if s.id == "antigravity")
    agy_data = json.loads(agy_path.read_text(encoding="utf-8"))
    assert "ghosthand" in agy_data["mcpServers"]

    zcode_path = next(s.config_path for s in specs if s.id == "zcode")
    zcode_data = json.loads(zcode_path.read_text(encoding="utf-8"))
    assert "ghosthand" in zcode_data["mcpServers"]

    oc_data = json.loads(opencode_path.read_text(encoding="utf-8"))
    assert "existing" in oc_data["mcp"]
    assert oc_data["mcp"]["ghosthand"]["type"] == "local"
    assert oc_data["mcp"]["ghosthand"]["command"][:2] == ["uvx", "ghosthand-computer-use"]

    fb_path = next(s.config_path for s in specs if s.id == "freebuff")
    fb_data = json.loads(fb_path.read_text(encoding="utf-8"))
    assert "ghosthand" in fb_data["mcpServers"]

    codex_txt = codex_path.read_text(encoding="utf-8")
    assert "[mcp_servers.other]" in codex_txt
    assert "[mcp_servers.ghosthand]" in codex_txt


def test_harness_aliases_and_deduplication(tmp_path: Path) -> None:
    results = configure_harnesses(
        ["agy", "antigravity", "opencode-cli", "claude-cli", "claude", "zcode", "codex-cli"],
        profile="full",
        mode="python",
        dry_run=False,
        home=tmp_path,
    )
    configured = [r["harness"] for r in results]
    assert configured == ["antigravity", "opencode", "claude-code", "zcode", "codex"]
    assert (tmp_path / ".gemini" / "config" / "mcp_config.json").is_file()
    assert (tmp_path / ".zcode" / "mcp.json").is_file()
    assert (tmp_path / ".claude.json").is_file()
