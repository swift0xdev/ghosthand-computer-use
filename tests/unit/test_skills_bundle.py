"""Unit tests for GhostHand's bundled computer-use Agent Skills, MCP resources, and installer."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ghosthand.config import GhostHandConfig
from ghosthand.mcp.server import build_mcp_server
from ghosthand.skills_registry import (
    get_bundled_skill,
    install_bundled_skills,
    list_bundled_skills,
)


def test_all_four_bundled_skills_exist_with_valid_frontmatter() -> None:
    skills = list_bundled_skills()
    names = {s.name for s in skills}
    assert {
        "ghosthand",
        "ghosthand-browser-mastery",
        "ghosthand-speed-and-precision",
        "ghosthand-error-recovery-and-safety",
    }.issubset(names)

    for s in skills:
        assert s.description.strip(), f"Skill {s.name} must have a frontmatter description"
        assert len(s.content) > 600, f"Skill {s.name} should contain comprehensive operator guidance"

    browser = get_bundled_skill("ghosthand-browser-mastery")
    assert browser is not None
    assert "autocomplete" in browser.content.lower()
    assert "app_action" in browser.content

    speed = get_bundled_skill("ghosthand-speed-and-precision")
    assert speed is not None
    assert "act_batch" in speed.content
    assert "include_screenshot=False" in speed.content

    recovery = get_bundled_skill("ghosthand-error-recovery-and-safety")
    assert recovery is not None
    assert "prefer_uia=False" in recovery.content
    assert "UNTRUSTED DATA" in recovery.content


def test_install_bundled_skills_writes_to_temp_harness_homes(tmp_path: Path) -> None:
    res = install_bundled_skills(
        targets=("agents", "agy", "antigravity", "claude-cli", "opencode-cli", "zcode"),
        home=tmp_path,
    )
    assert len(res) == 20  # 4 skills x 5 deduplicated targets
    assert all(item["written"] is True for item in res)

    for rel in (
        ".agents/skills/ghosthand-browser-mastery/SKILL.md",
        ".agents/skills/ghosthand-speed-and-precision/SKILL.md",
        ".agents/skills/ghosthand-error-recovery-and-safety/SKILL.md",
        ".gemini/config/skills/ghosthand-browser-mastery/SKILL.md",
        ".claude/skills/ghosthand-speed-and-precision/SKILL.md",
        ".config/opencode/skills/ghosthand/SKILL.md",
        ".zcode/skills/ghosthand/SKILL.md",
    ):
        assert (tmp_path / rel).is_file()

    with pytest.raises(ValueError):
        install_bundled_skills(targets=("nonexistent_target",), home=tmp_path)


def test_mcp_server_exposes_skill_resources_and_playbook_prompts() -> None:
    mcp, _ = build_mcp_server(GhostHandConfig(profile="full"), manage_background=False)
    resources = mcp._resource_manager._resources
    assert "ghosthand://skills" in resources
    assert "ghosthand://skills/ghosthand-browser-mastery" in resources
    assert "ghosthand://skills/ghosthand-speed-and-precision" in resources
    assert "ghosthand://skills/ghosthand-error-recovery-and-safety" in resources

    index_payload = json.loads(resources["ghosthand://skills"].fn())
    assert index_payload["count"] >= 4

    prompts = mcp._prompt_manager._prompts
    assert "browser_mastery_playbook" in prompts
    assert "speed_and_precision_playbook" in prompts
    assert "error_recovery_and_safety_playbook" in prompts
    assert "Omnibox Autocomplete" in prompts["browser_mastery_playbook"].fn()
