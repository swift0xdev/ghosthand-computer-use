"""Unit tests for Section 9 & 10 upgrades: WGC backend, in-memory OCR, hybrid drivers, signed audit chain, policy presets."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

from PIL import Image
import pytest
from starlette.testclient import TestClient

from ghosthand.apps.browser import BrowserDriver
from ghosthand.apps.explorer import ExplorerDriver
from ghosthand.capture.engine import CaptureEngine
from ghosthand.capture.wgc import WGCCaptureBackend, probe_wgc_capability
from ghosthand.config import GhostHandConfig
from ghosthand.dashboard import create_dashboard_app
from ghosthand.mcp.server import build_mcp_server
from ghosthand.ocr.winrt_ocr import WinRTOCREngine
from ghosthand.policy.presets import (
    apply_policy_preset,
    get_policy_preset,
    list_policy_presets,
)
from ghosthand.session import (
    GENESIS_HASH,
    SessionRecorder,
    generate_html_replay,
    verify_session_chain,
)
from ghosthand.types import CDPTargetInfo, Rect


def test_hash_chained_and_hmac_signed_session_receipts(tmp_path: Path) -> None:
    key = "ghosthand-hmac-test-key"
    rec = SessionRecorder(
        tmp_path,
        enabled=True,
        session_id="chained_01",
        signing_key=key,
    )
    e1 = rec.record(kind="observe", action="observe_desktop", ok=True, elapsed_ms=10.5, message="obs 1")
    e2 = rec.record(kind="act", action="click", ok=True, elapsed_ms=14.2, message="clicked Save")
    e3 = rec.record(kind="act", action="type_text", ok=True, elapsed_ms=8.1, message="typed hello")

    assert e1.prev_hash == GENESIS_HASH
    assert e2.prev_hash == e1.event_hash
    assert e3.prev_hash == e2.event_hash
    assert e1.signature and e2.signature and e3.signature

    ok_res = verify_session_chain(rec.log_path, signing_key=key)
    assert ok_res.valid is True
    assert ok_res.verified_events == 3
    assert ok_res.signed_events == 3
    assert ok_res.broken_at_seq is None

    # Wrong HMAC signing key fails verification
    bad_key = verify_session_chain(rec.log_path, signing_key="wrong-key")
    assert bad_key.valid is False
    assert bad_key.broken_at_seq == 1

    # HTML replay embeds VERIFIED CHAIN badge
    html_ok = generate_html_replay(rec.log_path)
    assert "VERIFIED CHAIN" in html_ok.read_text(encoding="utf-8")

    # Tamper with event #2 payload -> must be caught at seq=2
    lines = rec.log_path.read_text(encoding="utf-8").splitlines()
    obj2 = json.loads(lines[1])
    obj2["message"] = "tampered message"
    lines[1] = json.dumps(obj2)
    rec.log_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    tampered = verify_session_chain(rec.log_path, signing_key=key)
    assert tampered.valid is False
    assert tampered.broken_at_seq == 2
    assert "Tampered" in tampered.reason

    html_bad = generate_html_replay(rec.log_path)
    assert "CHAIN BROKEN" in html_bad.read_text(encoding="utf-8")


def test_named_policy_presets_and_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    presets = list_policy_presets()
    names = {p.name for p in presets}
    assert {"observer-only", "browser-only", "ide-only", "office-safe", "unrestricted-local"} <= names

    cfg = GhostHandConfig()
    apply_policy_preset(cfg, "observer-only")
    assert cfg.policy.dry_run is True
    assert cfg.policy.allow_mcp_policy_override is False

    cfg_browser = GhostHandConfig()
    apply_policy_preset(cfg_browser, "browser-only")
    assert "chrome.exe" in cfg_browser.policy.allowed_processes
    assert cfg_browser.policy.enable_human_guardian is True

    monkeypatch.setenv("GHOSTHAND_POLICY_PRESET", "ide-only")
    env_cfg = GhostHandConfig.from_env()
    assert env_cfg.policy_preset == "ide-only"
    assert "code.exe" in env_cfg.policy.allowed_processes

    with pytest.raises(ValueError):
        get_policy_preset("nonexistent-preset")


def test_wgc_capability_probe_and_capture_engine_dispatch() -> None:
    cap = probe_wgc_capability()
    assert cap.os_supported is True
    assert cap.d3d11_available is True

    eng = CaptureEngine(backend="wgc")
    assert eng.backend == "wgc"
    fake_img = Image.new("RGB", (64, 64), (10, 20, 30))
    fake_rect = Rect(left=0, top=0, right=64, bottom=64)

    with (
        patch.object(WGCCaptureBackend, "is_available", return_value=True),
        patch.object(
            WGCCaptureBackend, "capture_monitor", return_value=(fake_img, fake_rect, 1.1)
        ) as mock_wgc,
    ):
        img, rect, ms = eng.capture_monitor(0)
        assert img.size == (64, 64)
        assert rect == fake_rect
        assert ms == 1.1
        mock_wgc.assert_called_once_with(0)


def test_winrt_ocr_backend_is_in_memory_without_tempfiles() -> None:
    ocr = WinRTOCREngine()
    try:
        assert ocr.backend_name in ("inprocess_winrt", "powershell_winrt_memstream")
    finally:
        ocr.close()


def test_hybrid_cdp_browser_and_uia_explorer_drivers(tmp_path: Path) -> None:
    cfg = GhostHandConfig()
    cfg.policy.dry_run = False
    cfg.session.directory = tmp_path
    _, rt = build_mcp_server(cfg, manage_background=False)
    try:
        # 1. BrowserDriver uses CDP directly when a local DevTools tab is discovered
        fake_tab = CDPTargetInfo(
            id="TAB_1",
            title="Home",
            url="https://example.com",
            type="page",
            ws_url="ws://127.0.0.1:9222/devtools/page/TAB_1",
            port=9222,
        )
        bdrv = BrowserDriver()
        with (
            patch("ghosthand.apps.browser.discover_cdp_targets", return_value=[fake_tab]),
            patch("ghosthand.apps.browser.CDPClient.navigate", new_callable=AsyncMock, return_value={"frameId": "1"}),
        ):
            res = bdrv.execute("navigate", {"url": "https://example.org"}, rt)
            assert res.ok is True
            assert res.method == "app_driver.browser.cdp"

        # 2. ExplorerDriver uses UIA ValuePattern first before Alt+D fallback
        edrv = ExplorerDriver()
        with (
            patch.object(edrv, "ensure_target_focused", return_value=12345),
            patch.object(edrv, "_try_uia_navigate_path", return_value=True),
            patch.object(rt.keyboard, "press_key") as mock_key,
            patch.object(rt.keyboard, "press_chord") as mock_chord,
        ):
            res_exp = edrv.execute("navigate_path", {"path": str(tmp_path)}, rt)
            assert res_exp.ok is True
            assert res_exp.method == "app_driver.explorer.uia"
            mock_key.assert_called_once_with("enter")
            mock_chord.assert_not_called()

        # 3. Studio session detail endpoint reports cryptographic chain validity
        rt.recorder.record(kind="observe", action="observe_desktop", ok=True, elapsed_ms=3.0)
        client = TestClient(create_dashboard_app(rt))
        detail = client.get(f"/api/sessions/{rt.recorder.session_id}").json()
        assert detail["ok"] is True
        assert detail["chain_valid"] is True
    finally:
        rt.stop_background()
