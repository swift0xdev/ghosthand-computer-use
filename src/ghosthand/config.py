"""Layered configuration for GhostHand Computer Use."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field


class CaptureConfig(BaseModel):
    backend: Literal["auto", "wgc", "mss", "print_window"] = "auto"
    image_format: Literal["webp", "jpeg", "png"] = "webp"
    quality: int = Field(default=80, ge=10, le=100)
    max_dimension: int = Field(default=1600, ge=320, le=7680)
    som_enabled: bool = True
    som_max_labels: int = Field(default=120, ge=1, le=500)
    diff_block_size: int = Field(default=32, ge=8, le=128)
    diff_threshold: float = Field(default=0.005, ge=0.0, le=1.0)


class UIAConfig(BaseModel):
    max_depth: int = Field(default=18, ge=1, le=64)
    max_nodes: int = Field(default=1500, ge=50, le=20000)
    max_pruned_elements: int = Field(default=180, ge=10, le=1000)
    walk_timeout_ms: int = Field(default=1500, ge=100, le=15000)
    include_offscreen: bool = False
    com_call_timeout_s: float = Field(default=8.0, ge=0.5, le=60.0)


class InputConfig(BaseModel):
    smooth_mouse: bool = True
    smooth_scroll: bool = True
    sync_cursor_on_uia: bool = True
    spatial_shortcut_cursor: bool = True
    mouse_duration_ms: int = Field(default=135, ge=0, le=2000)
    typing_chunk_threshold: int = Field(default=200, ge=20, le=5000)
    use_clipboard_for_long_text: bool = False
    verify_after_action: bool = True
    idle_wait_ms: int = Field(default=70, ge=0, le=5000)
    change_timeout_ms: int = Field(default=420, ge=50, le=10000)


class VisualFXConfig(BaseModel):
    enabled: bool = True
    theme: Literal["arctic_frost", "neon_cyan", "obsidian_pulse"] = "arctic_frost"
    show_border_aura: bool = True
    show_cursor_aura: bool = True
    show_click_ripples: bool = True
    show_target_box: bool = True
    show_status_pill: bool = True
    hide_system_cursor: bool = True
    lock_human_input: bool = True
    border_intensity: float = Field(default=1.0, ge=0.3, le=1.6)
    fps: int = Field(default=120, ge=20, le=144)
    idle_timeout_s: float = Field(default=18.0, ge=0.5, le=120.0)


class PolicyConfig(BaseModel):
    dry_run: bool = False
    require_fresh_state: bool = False
    state_max_age_ms: int = Field(default=30000, ge=1000, le=600000)
    allowed_processes: list[str] = Field(default_factory=list)
    allowed_hwnds: list[int] = Field(default_factory=list)
    blocked_processes: list[str] = Field(
        default_factory=lambda: [
            "1password.exe",
            "bitwarden.exe",
            "keepass.exe",
            "keepassxc.exe",
            "lastpass.exe",
            "dashlane.exe",
            "consent.exe",
            "credentialuibroker.exe",
            "lockapp.exe",
            "logonui.exe",
        ]
    )
    blocked_title_keywords: list[str] = Field(
        default_factory=lambda: [
            "windows security",
            "user account control",
            "1password",
            "bitwarden",
            "keepass",
        ]
    )
    block_destructive_shortcuts: bool = True
    redact_passwords: bool = True
    scrub_session_secrets: bool = True
    allowed_region: tuple[int, int, int, int] | None = None
    enable_killswitch: bool = True
    enable_corner_abort: bool = False
    enable_human_guardian: bool = False
    human_guardian_drift_px: int = Field(default=60, ge=15, le=500)
    allow_mcp_policy_override: bool = False
    allow_mcp_killswitch_reset: bool = False


class SessionConfig(BaseModel):
    enabled: bool = True
    save_screenshots: bool = False
    directory: Path = Field(
        default_factory=lambda: Path.home() / ".ghosthand" / "sessions"
    )
    max_state_history: int = Field(default=32, ge=4, le=256)
    signing_key: str | None = None


class CDPConfig(BaseModel):
    enabled: bool = True
    ports: list[int] = Field(default_factory=lambda: [9222, 9223, 9229, 9333])
    connect_timeout_s: float = Field(default=1.5, ge=0.2, le=10.0)


class GhostHandConfig(BaseModel):
    profile: Literal["compact", "full"] = "full"
    transport: Literal["stdio", "streamable-http"] = "stdio"
    host: str = "127.0.0.1"
    port: int = Field(default=8765, ge=1024, le=65535)
    dashboard_token: str | None = None
    policy_preset: str | None = None
    prewarm_ocr: bool = False
    capture: CaptureConfig = Field(default_factory=CaptureConfig)
    uia: UIAConfig = Field(default_factory=UIAConfig)
    input: InputConfig = Field(default_factory=InputConfig)
    policy: PolicyConfig = Field(default_factory=PolicyConfig)
    session: SessionConfig = Field(default_factory=SessionConfig)
    cdp: CDPConfig = Field(default_factory=CDPConfig)
    visual_fx: VisualFXConfig = Field(default_factory=VisualFXConfig)

    @classmethod
    def load(cls, path: Path | None = None) -> GhostHandConfig:
        """Load configuration from JSON file (./ghosthand.json or ~/.ghosthand/config.json) + env overrides."""
        candidates = [
            path,
            Path.cwd() / "ghosthand.json",
            Path.home() / ".ghosthand" / "config.json",
        ]
        base_data: dict = {}
        for cand in candidates:
            if cand is not None and cand.exists():
                try:
                    raw = json.loads(cand.read_text(encoding="utf-8"))
                    if isinstance(raw, dict):
                        base_data = raw
                        break
                except Exception:
                    pass
        cfg = cls.model_validate(base_data) if base_data else cls()
        return cls._apply_env(cfg)

    @classmethod
    def from_env(cls) -> GhostHandConfig:
        return cls.load()

    @classmethod
    def _apply_env(cls, cfg: GhostHandConfig) -> GhostHandConfig:
        from ghosthand.policy.presets import apply_policy_preset

        preset = os.getenv("GHOSTHAND_POLICY_PRESET") or cfg.policy_preset
        if preset:
            apply_policy_preset(cfg, preset)
        if profile := os.getenv("GHOSTHAND_PROFILE"):
            if profile in ("compact", "full"):
                cfg.profile = profile  # type: ignore[assignment]
        if backend := os.getenv("GHOSTHAND_CAPTURE_BACKEND"):
            if backend in ("auto", "wgc", "mss", "print_window"):
                cfg.capture.backend = backend  # type: ignore[assignment]
        if dry_run := os.getenv("GHOSTHAND_DRY_RUN"):
            cfg.policy.dry_run = dry_run.lower() in ("1", "true", "yes")
        if allowed := os.getenv("GHOSTHAND_ALLOWED_PROCESSES"):
            cfg.policy.allowed_processes = [
                p.strip().lower() for p in allowed.split(",") if p.strip()
            ]
        if session_dir := os.getenv("GHOSTHAND_SESSION_DIR"):
            cfg.session.directory = Path(session_dir)
        if sign_key := os.getenv("GHOSTHAND_AUDIT_SIGNING_KEY"):
            cfg.session.signing_key = sign_key.strip() or None
        if redact := os.getenv("GHOSTHAND_REDACT_PASSWORDS"):
            cfg.policy.redact_passwords = redact.lower() in ("1", "true", "yes")
        if prewarm := os.getenv("GHOSTHAND_PREWARM_OCR"):
            cfg.prewarm_ocr = prewarm.lower() in ("1", "true", "yes")
        if token := os.getenv("GHOSTHAND_DASHBOARD_TOKEN"):
            cfg.dashboard_token = token.strip() or None
        if mcp_pol := os.getenv("GHOSTHAND_ALLOW_MCP_POLICY_OVERRIDE"):
            cfg.policy.allow_mcp_policy_override = mcp_pol.lower() in ("1", "true", "yes")
        if mcp_ks := os.getenv("GHOSTHAND_ALLOW_MCP_KILLSWITCH_RESET"):
            cfg.policy.allow_mcp_killswitch_reset = mcp_ks.lower() in ("1", "true", "yes")
        if vfx := os.getenv("GHOSTHAND_VISUAL_FX"):
            cfg.visual_fx.enabled = vfx.lower() in ("1", "true", "yes")
        if vfx_theme := os.getenv("GHOSTHAND_VISUAL_FX_THEME"):
            if vfx_theme in ("arctic_frost", "neon_cyan", "obsidian_pulse"):
                cfg.visual_fx.theme = vfx_theme  # type: ignore[assignment]
        if hide_cur := os.getenv("GHOSTHAND_HIDE_CURSOR"):
            cfg.visual_fx.hide_system_cursor = hide_cur.lower() in ("1", "true", "yes")
        if lock_in := os.getenv("GHOSTHAND_LOCK_INPUT"):
            cfg.visual_fx.lock_human_input = lock_in.lower() in ("1", "true", "yes")
        return cfg
