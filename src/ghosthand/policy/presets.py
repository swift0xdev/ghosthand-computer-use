"""Named production security policy presets for GhostHand Computer Use."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ghosthand.config import GhostHandConfig


@dataclass(frozen=True, slots=True)
class PolicyPresetSpec:
    name: str
    description: str
    dry_run: bool
    allowed_processes: tuple[str, ...]
    block_destructive_shortcuts: bool = True
    redact_passwords: bool = True
    scrub_session_secrets: bool = True
    enable_human_guardian: bool = True
    enable_corner_abort: bool = False
    allow_mcp_policy_override: bool = False
    allow_mcp_killswitch_reset: bool = False


POLICY_PRESETS: dict[str, PolicyPresetSpec] = {
    "observer-only": PolicyPresetSpec(
        name="observer-only",
        description="Read-only observation mode: dry_run=True, zero input injection, full redaction.",
        dry_run=True,
        allowed_processes=(),
        enable_human_guardian=False,
    ),
    "browser-only": PolicyPresetSpec(
        name="browser-only",
        description="Restricts automation strictly to Chromium/Edge/Brave/Firefox browsers with human takeover guardian.",
        dry_run=False,
        allowed_processes=("chrome.exe", "msedge.exe", "brave.exe", "firefox.exe"),
        enable_human_guardian=True,
    ),
    "ide-only": PolicyPresetSpec(
        name="ide-only",
        description="Restricts automation to VS Code, Cursor, Windsurf, and Windows Terminal with human takeover guardian.",
        dry_run=False,
        allowed_processes=("code.exe", "cursor.exe", "windsurf.exe", "windowsterminal.exe", "pwsh.exe"),
        enable_human_guardian=True,
    ),
    "office-safe": PolicyPresetSpec(
        name="office-safe",
        description="Restricts automation to Notepad, Office, Explorer, and browsers with human guardian + corner abort.",
        dry_run=False,
        allowed_processes=(
            "notepad.exe",
            "winword.exe",
            "excel.exe",
            "powerpnt.exe",
            "explorer.exe",
            "chrome.exe",
            "msedge.exe",
        ),
        enable_human_guardian=True,
        enable_corner_abort=True,
    ),
    "unrestricted-local": PolicyPresetSpec(
        name="unrestricted-local",
        description="Full local desktop automation while keeping password-manager blocklists, redaction, and shortcut guards.",
        dry_run=False,
        allowed_processes=(),
        enable_human_guardian=False,
    ),
}


def list_policy_presets() -> list[PolicyPresetSpec]:
    return list(POLICY_PRESETS.values())


def get_policy_preset(name: str) -> PolicyPresetSpec:
    key = name.strip().lower()
    if key not in POLICY_PRESETS:
        valid = ", ".join(sorted(POLICY_PRESETS.keys()))
        raise ValueError(f"Unknown policy preset '{name}'. Available presets: {valid}")
    return POLICY_PRESETS[key]


def apply_policy_preset(cfg: GhostHandConfig, preset_name: str) -> GhostHandConfig:
    """Apply a named security policy preset onto a GhostHandConfig instance."""
    spec = get_policy_preset(preset_name)
    cfg.policy_preset = spec.name
    cfg.policy.dry_run = spec.dry_run
    cfg.policy.allowed_processes = list(spec.allowed_processes)
    cfg.policy.block_destructive_shortcuts = spec.block_destructive_shortcuts
    cfg.policy.redact_passwords = spec.redact_passwords
    cfg.policy.scrub_session_secrets = spec.scrub_session_secrets
    cfg.policy.enable_human_guardian = spec.enable_human_guardian
    cfg.policy.enable_corner_abort = spec.enable_corner_abort
    cfg.policy.allow_mcp_policy_override = spec.allow_mcp_policy_override
    cfg.policy.allow_mcp_killswitch_reset = spec.allow_mcp_killswitch_reset
    return cfg
