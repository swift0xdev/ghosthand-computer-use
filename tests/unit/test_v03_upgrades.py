"""Unit tests for GhostHand v0.3 upgrades: alignment, redaction, OCR-UIA fusion, tiling, config."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PIL import Image

from ghosthand.config import GhostHandConfig
from ghosthand.errors import PolicyBlockedError
from ghosthand.grounding import fuse_ocr_into_elements, resolve_text_target
from ghosthand.policy.redactor import redact_sensitive_regions, scrub_dict, scrub_secrets
from ghosthand.session import SessionRecorder, load_session_events
from ghosthand.types import NormalizedPoint, OCRLine, OCRResult, Point, Rect, UIElement, UIStateSnapshot
from ghosthand.uia.pruner import prune_uia_nodes, reproject_elements
from ghosthand.uia.walker import RawUIANode
from ghosthand.win32.launcher import compute_snap_rect, launch_app


def test_reproject_and_adapter_noise_filtering() -> None:
    desktop = Rect(left=0, top=0, right=2000, bottom=1000)
    raw = [
        RawUIANode(1, None, 0, "Chrome", "Window", "", "Chrome_WidgetWin_1", None, desktop, True, False, False, (), 1, ()),
        RawUIANode(2, 1, 1, "Overlay", "Pane", "", "Intermediate D3D Window", None, Rect(left=0, top=0, right=1000, bottom=500), True, False, False, (), 1, ()),
        RawUIANode(3, 1, 1, "Password", "Edit", "pwd", "Edit", "supersecret", Rect(left=900, top=450, right=1100, bottom=550), True, False, False, ("Value",), 1, (), is_password=True),
    ]
    pruned = prune_uia_nodes(
        raw,
        reference_bounds=Rect(left=400, top=200, right=1600, bottom=800),
        extra_noise_classes=frozenset({"Intermediate D3D Window"}),
    )
    assert len(pruned) == 2
    assert pruned[1].value == "***"
    assert pruned[1].is_password is True

    reproj = reproject_elements(pruned, desktop)
    assert reproj[1].normalized_center == NormalizedPoint(x=500, y=500)


def test_visual_password_redaction_and_session_secret_scrubbing(tmp_path: Path) -> None:
    img = Image.new("RGB", (400, 200), (255, 255, 255))
    pwd = UIElement(
        element_id="e1",
        som_id=1,
        name="API Key",
        control_type="Edit",
        bounds=Rect(left=40, top=60, right=260, bottom=100),
        center=Point(x=150, y=80),
        is_interactive=True,
    )
    masked, cnt = redact_sensitive_regions(img, [pwd], reference_bounds=Rect(left=0, top=0, right=400, bottom=200))
    assert cnt == 1
    assert masked.tobytes() != img.tobytes()

    assert "[REDACTED]" in scrub_secrets("token=ghp_123456789012345678901234567890")
    cleaned = scrub_dict({"password": "abc", "note": "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9"})
    assert cleaned["password"] == "[REDACTED]"
    assert "[REDACTED]" in cleaned["note"]

    rec = SessionRecorder(tmp_path, enabled=True, session_id="sec_test", scrub_secrets_enabled=True)
    rec.record(
        kind="act",
        action="type_text",
        message="Typed sk-abcdefghijklmnopqrstuvwx",
        details={"api_key": "secret123"},
    )
    loaded = load_session_events(rec.log_path)
    assert "sk-abcdef" not in loaded[0].message
    assert loaded[0].details["api_key"] == "[REDACTED]"


def test_ocr_uia_fusion_and_resolve_text_target() -> None:
    ref = Rect(left=0, top=0, right=1000, bottom=1000)
    uia_btn = UIElement(
        element_id="e1", som_id=1, name="Save", control_type="Button",
        bounds=Rect(left=10, top=10, right=100, bottom=50), center=Point(x=55, y=30), is_interactive=True,
    )
    ocr = OCRResult(
        language="en-US",
        text="Save\nExport PDF",
        lines=(
            OCRLine(text="Save", bounds=Rect(left=12, top=12, right=98, bottom=48)),
            OCRLine(text="Export PDF", bounds=Rect(left=300, top=400, right=460, bottom=440)),
        ),
        available=True,
    )
    fused = fuse_ocr_into_elements([uia_btn], ocr, reference_bounds=ref)
    assert len(fused) == 2
    assert fused[1].element_id == "ocr_1"
    assert fused[1].som_id == 2

    snap = UIStateSnapshot(
        state_id="st_0001", timestamp_ms=1000, reference_bounds=ref, elements=tuple(fused), ocr=ocr
    )
    hit_uia = resolve_text_target("Save", snap)
    assert hit_uia is not None and hit_uia.source == "uia" and hit_uia.element_id == "e1"

    hit_ocr = resolve_text_target("Export PDF", snap)
    assert hit_ocr is not None and hit_ocr.source == "ocr" and hit_ocr.som_id == 2


def test_window_snap_positions_and_launch_guard() -> None:
    work = Rect(left=100, top=0, right=2020, bottom=1040)
    assert compute_snap_rect(work, "left_half") == Rect(left=100, top=0, right=1060, bottom=1040)
    assert compute_snap_rect(work, "right_half") == Rect(left=1060, top=0, right=2020, bottom=1040)
    assert compute_snap_rect(work, "bottom_right") == Rect(left=1060, top=520, right=2020, bottom=1040)
    center = compute_snap_rect(work, "center")
    assert center.left > work.left and center.right < work.right

    with pytest.raises(PolicyBlockedError):
        launch_app("diskpart.exe", dry_run=True)

    pid, win = launch_app("notepad.exe", dry_run=True)
    assert pid is None and win is None


def test_config_file_loading(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg_path = tmp_path / "ghosthand.json"
    cfg_path.write_text(
        json.dumps({"profile": "compact", "policy": {"redact_passwords": False}}),
        encoding="utf-8",
    )
    monkeypatch.setenv("GHOSTHAND_REDACT_PASSWORDS", "true")
    cfg = GhostHandConfig.load(cfg_path)
    assert cfg.profile == "compact"
    assert cfg.policy.redact_passwords is True
