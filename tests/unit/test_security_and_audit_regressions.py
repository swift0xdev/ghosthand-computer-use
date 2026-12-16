"""Regression tests for the GhostHand full security, reliability, and bug-fix audit."""

from __future__ import annotations

import json
from pathlib import Path
import time
import tomllib
from unittest.mock import patch

from PIL import Image
import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from ghosthand.apps import create_default_registry
from ghosthand.cdp.client import (
    CDPClient,
    validate_cdp_navigation_url,
    validate_cdp_port,
    validate_cdp_target_id,
    validate_cdp_ws_url,
)
from ghosthand.cdp.inspector import CDPInspector, CDPTabManager
from ghosthand.cli.harnesses import HarnessSpec, _upsert_toml_config, configure_harnesses
from ghosthand.config import GhostHandConfig, PolicyConfig
from ghosthand.dashboard import create_dashboard_app
from ghosthand.errors import CDPError, GhostHandError, InputError, OCRError, PolicyBlockedError
from ghosthand.input.keyboard import KeyboardController
from ghosthand.mcp.server import build_mcp_server, serve
from ghosthand.ocr.winrt_ocr import WinRTOCREngine
from ghosthand.policy.rules import PolicyEngine
from ghosthand.types import Point, Rect, UIElement, UIStateSnapshot
from ghosthand.uia.patterns import read_element_text_pattern
from ghosthand.uia.pruner import prune_uia_nodes
from ghosthand.uia.walker import RawUIANode
from ghosthand.win32.launcher import launch_app


def test_studio_blocks_dns_rebinding_csrf_and_enforces_token(tmp_path: Path) -> None:
    cfg = GhostHandConfig()
    cfg.policy.dry_run = True
    cfg.session.directory = tmp_path
    _, rt = build_mcp_server(cfg, manage_background=False)
    try:
        app = create_dashboard_app(rt)
        client = TestClient(app)

        # 1. DNS-rebinding Host header rejected
        rebind = client.get("/api/status", headers={"Host": "evil-rebind.attacker.com:8770"})
        assert rebind.status_code == 403
        assert rebind.json()["error"] == "forbidden_host"

        # 2. Cross-origin POST CSRF rejected
        cross_origin = client.post(
            "/api/workflow/run",
            headers={"Origin": "https://attacker.example", "Content-Type": "application/json"},
            content=json.dumps({"steps": [{"action": "observe"}]}),
        )
        assert cross_origin.status_code == 403
        assert cross_origin.json()["error"] == "csrf_blocked"

        # 3. Null Origin & Sec-Fetch-Site: cross-site rejected
        null_origin = client.post("/api/killswitch/reset", headers={"Origin": "null"})
        assert null_origin.status_code == 403

        sec_fetch = client.post(
            "/api/policy",
            headers={"Sec-Fetch-Site": "cross-site"},
            json={"dry_run": False},
        )
        assert sec_fetch.status_code == 403

        # 4. Browser simple-request Content-Type (no-cors fetch / HTML form) rejected
        simple_form = client.post(
            "/api/policy",
            headers={"Content-Type": "text/plain"},
            content='{"dry_run": false}',
        )
        assert simple_form.status_code == 403

        # 5. Same-origin browser request without X-GhostHand-Request header rejected, with header accepted
        missing_hdr = client.post(
            "/api/policy",
            headers={"Origin": "http://testserver", "Content-Type": "application/json"},
            content=json.dumps({"dry_run": True}),
        )
        assert missing_hdr.status_code == 403

        valid_same_origin = client.post(
            "/api/policy",
            headers={
                "Origin": "http://testserver",
                "Content-Type": "application/json",
                "X-GhostHand-Request": "1",
            },
            content=json.dumps({"dry_run": True}),
        )
        assert valid_same_origin.status_code == 200
        assert valid_same_origin.headers["X-Frame-Options"] == "DENY"

        # 6. Session detail rejects invalid session IDs
        bad_sid = client.get("/api/sessions/..invalid$id")
        assert bad_sid.status_code == 400

        # 7. Cross-origin WebSocket rejected
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(
                "/ws/live", headers={"Origin": "https://evil.example"}
            ):
                pass

        # 8. Dashboard bearer token enforcement
        rt.config.dashboard_token = "s3cr3t-studio-tok"
        unauth = client.get("/api/status")
        assert unauth.status_code == 401

        authed = client.get(
            "/api/status", headers={"Authorization": "Bearer s3cr3t-studio-tok"}
        )
        assert authed.status_code == 200
        assert authed.json()["ok"] is True
    finally:
        rt.stop_background()


async def test_mcp_cannot_escape_operator_policy_or_reset_hardware_killswitch(tmp_path: Path) -> None:
    cfg = GhostHandConfig(profile="full")
    cfg.policy.dry_run = True
    cfg.policy.allowed_processes = ["notepad.exe", "code.exe"]
    cfg.policy.allowed_region = (100, 100, 900, 700)
    cfg.session.directory = tmp_path
    srv, rt = build_mcp_server(cfg, manage_background=False)
    try:
        # Attempt 1: disable operator dry_run via MCP -> blocked
        r_dry = json.loads(
            (await srv.call_tool("set_policy_scope", {"dry_run": False})).content[0].text
        )
        assert r_dry["ok"] is False and r_dry["error"] == "policy_blocked"
        assert rt.config.policy.dry_run is True

        # Attempt 2: clear allowed_processes=[] via MCP -> blocked
        r_clear = json.loads(
            (await srv.call_tool("set_policy_scope", {"allowed_processes": []})).content[0].text
        )
        assert r_clear["ok"] is False and r_clear["error"] == "policy_blocked"

        # Attempt 3: widen allowed_processes to powershell.exe -> blocked
        r_widen = json.loads(
            (
                await srv.call_tool(
                    "set_policy_scope", {"allowed_processes": ["notepad.exe", "powershell.exe"]}
                )
            ).content[0].text
        )
        assert r_widen["ok"] is False and r_widen["error"] == "policy_blocked"

        # Attempt 4: widen allowed_region beyond baseline -> blocked
        r_reg = json.loads(
            (
                await srv.call_tool(
                    "set_policy_scope", {"allowed_region": [0, 0, 1920, 1080]}
                )
            ).content[0].text
        )
        assert r_reg["ok"] is False and r_reg["error"] == "policy_blocked"

        # Attempt 5: narrow allowed_processes to subset ['notepad.exe'] -> permitted!
        r_narrow = json.loads(
            (
                await srv.call_tool("set_policy_scope", {"allowed_processes": ["notepad.exe"]})
            ).content[0].text
        )
        assert r_narrow["ok"] is True
        assert rt.config.policy.allowed_processes == ["notepad.exe"]

        # Hardware kill-switch trip cannot be cleared by MCP agent
        rt.killswitch.trip("Global hotkey Ctrl+Alt+Shift+K pressed", hardware=True)
        r_ks = json.loads((await srv.call_tool("reset_killswitch", {})).content[0].text)
        assert r_ks["ok"] is False and r_ks["error"] == "policy_blocked"
        assert rt.killswitch.is_tripped is True

        # Human reset via Studio succeeds
        app = create_dashboard_app(rt)
        client = TestClient(app)
        human_reset = client.post("/api/killswitch/reset")
        assert human_reset.status_code == 200
        assert rt.killswitch.is_tripped is False
    finally:
        rt.stop_background()


def test_destructive_shortcut_modifier_aliases_blocked() -> None:
    eng = PolicyEngine(PolicyConfig())
    for alias_chord in (
        "LAlt+F4",
        "ralt+f4",
        "F4+Alt",
        "RWin+L",
        "super+l",
        "meta+r",
        "LCtrl+RAlt+Delete",
    ):
        with pytest.raises(PolicyBlockedError):
            eng.check_shortcut(alias_chord)


def test_launcher_and_app_driver_security_boundaries(tmp_path: Path) -> None:
    restricted_pol = PolicyEngine(PolicyConfig(allowed_processes=["notepad.exe"]))

    # UNC path blocked
    with pytest.raises(PolicyBlockedError):
        launch_app("\\\\attacker.example\\share\\payload.exe", dry_run=True)

    # Shell interpreters blocked by default unless explicitly allowlisted
    with pytest.raises(PolicyBlockedError):
        launch_app("powershell.exe", dry_run=True)
    with pytest.raises(PolicyBlockedError):
        launch_app("mshta.exe", dry_run=True)

    # URI injection & non-http schemes blocked
    with pytest.raises(PolicyBlockedError):
        launch_app("ms-settings:display;calc", dry_run=True)
    with pytest.raises(PolicyBlockedError):
        launch_app("javascript:alert(1)", dry_run=True)
    with pytest.raises(PolicyBlockedError):
        launch_app("file:///C:/Windows/System32/cmd.exe", dry_run=True)

    # Process outside allowed_processes blocked in launch_app
    with pytest.raises(PolicyBlockedError):
        launch_app("calc.exe", dry_run=True, policy=restricted_pol)

    # Allowed process succeeds
    pid, win = launch_app("notepad.exe", dry_run=True, policy=restricted_pol)
    assert pid is None and win is None

    # App drivers block unsafe URLs and Explorer command/UNC tricks
    cfg = GhostHandConfig()
    cfg.policy.dry_run = True
    cfg.session.directory = tmp_path
    _, rt = build_mcp_server(cfg, manage_background=False)
    try:
        reg = create_default_registry()
        with pytest.raises(GhostHandError):
            reg.get("browser").execute("navigate", {"url": "javascript:alert(1)"}, rt)
        with pytest.raises(GhostHandError):
            reg.get("browser").execute("navigate", {"url": "file:///C:/Windows/win.ini"}, rt)
        with pytest.raises(PolicyBlockedError):
            reg.get("explorer").execute("navigate_path", {"path": "\\\\evil\\share"}, rt)
        with pytest.raises(PolicyBlockedError):
            reg.get("explorer").execute("navigate_path", {"path": "cmd.exe"}, rt)
        with pytest.raises(PolicyBlockedError):
            reg.get("settings").execute("open_page", {"page": "display/../../cmd"}, rt)
    finally:
        rt.stop_background()


def test_cdp_ssrf_port_and_target_traversal_guards() -> None:
    # Valid loopback DevTools URL
    assert (
        validate_cdp_ws_url("ws://127.0.0.1:9222/devtools/page/ABC_123", allowed_ports=[9222])
        == "ws://127.0.0.1:9222/devtools/page/ABC_123"
    )

    # Non-loopback SSRF rejected
    with pytest.raises(CDPError):
        CDPClient("ws://169.254.169.254:9222/devtools/page/1")
    with pytest.raises(CDPError):
        CDPInspector("wss://attacker.example:9222/devtools/page/1")

    # Unlisted localhost port rejected
    with pytest.raises(CDPError):
        validate_cdp_port(8080, allowed_ports=[9222, 9229])
    with pytest.raises(CDPError):
        CDPClient("ws://127.0.0.1:8080/devtools/page/1", allowed_ports=[9222])

    # Non-devtools WebSocket path rejected
    with pytest.raises(CDPError):
        CDPClient("ws://127.0.0.1:9222/ws/admin", allowed_ports=[9222])

    # target_id path traversal rejected
    with pytest.raises(CDPError):
        validate_cdp_target_id("../../admin")
    with pytest.raises(CDPError):
        CDPTabManager().activate_tab(9222, "../secret", allowed_ports=[9222])

    # Unsafe navigation schemes rejected
    with pytest.raises(CDPError):
        validate_cdp_navigation_url("javascript:fetch('http://evil')")
    with pytest.raises(CDPError):
        validate_cdp_navigation_url("file:///C:/Users/Public/secret.txt")


async def test_inspect_element_crop_unpack_and_sensitive_field_redaction(tmp_path: Path) -> None:
    cfg = GhostHandConfig(profile="full")
    cfg.policy.dry_run = True
    cfg.session.directory = tmp_path
    srv, rt = build_mcp_server(cfg, manage_background=False)
    try:
        ref = Rect(left=0, top=0, right=800, bottom=600)
        btn = UIElement(
            element_id="e_btn",
            som_id=1,
            name="Submit",
            control_type="Button",
            bounds=Rect(left=100, top=100, right=220, bottom=150),
            center=Point(x=160, y=125),
            is_interactive=True,
        )
        api_key_box = UIElement(
            element_id="e_secret",
            som_id=2,
            name="OpenAI API Key",
            control_type="Edit",
            value="sk-live-supersecretvalue123456",
            bounds=Rect(left=100, top=200, right=360, bottom=240),
            center=Point(x=230, y=220),
            is_password=False,  # Missing Win32 password style bit, caught by semantic keyword
            is_interactive=True,
            patterns=("Value",),
        )
        snap = UIStateSnapshot(
            state_id=rt.store.next_state_id(),
            timestamp_ms=int(time.time() * 1000),
            reference_bounds=ref,
            elements=(btn, api_key_box),
        )
        rt.store.record(snap)

        # 1. Sensitive non-password element is redacted in read_element_text_pattern
        val, method = read_element_text_pattern(api_key_box)
        assert val == "***" and method == "redacted.password"

        # 2. inspect_element(include_crop=True) unpacks 2-tuple from capture_rect cleanly
        fake_crop = Image.new("RGB", (120, 50), (30, 144, 255))
        with patch.object(rt.capture, "capture_rect", return_value=(fake_crop, 1.2)):
            res_btn = await srv.call_tool(
                "inspect_element",
                {"element_id": "e_btn", "state_id": snap.state_id, "include_crop": True},
            )
            assert len(res_btn.content) == 2
            btn_meta = json.loads(res_btn.content[0].text)
            assert btn_meta["ok"] is True
            assert "crop_warning" not in btn_meta
            assert res_btn.content[1].type == "image"

            # 3. Sensitive API Key field redacts value, text_content, AND suppresses crop
            res_sec = await srv.call_tool(
                "inspect_element",
                {"element_id": "e_secret", "state_id": snap.state_id, "include_crop": True},
            )
            assert len(res_sec.content) == 1
            sec_meta = json.loads(res_sec.content[0].text)
            assert sec_meta["text_content"] == "***"
            assert sec_meta["element"]["value"] == "***"

        # 4. find_visual_template blocks UNC paths
        unc_tpl = json.loads(
            (
                await srv.call_tool(
                    "find_visual_template",
                    {"template_path": "\\\\evil.example\\share\\needle.png"},
                )
            ).content[0].text
        )
        assert unc_tpl["ok"] is False and unc_tpl["error"] == "policy_blocked"
    finally:
        rt.stop_background()


def test_keyboard_press_chord_releases_modifiers_on_mid_chord_failure() -> None:
    kb = KeyboardController()
    events: list[tuple[str, str]] = []

    def fake_down(spec):  # type: ignore[no-untyped-def]
        if spec.name == "p":
            raise InputError("Simulated UIPI failure on final chord key")
        events.append(("down", spec.name))

    def fake_up(spec):  # type: ignore[no-untyped-def]
        events.append(("up", spec.name))

    with (
        patch.object(kb, "key_down", side_effect=fake_down),
        patch.object(kb, "key_up", side_effect=fake_up),
    ):
        with pytest.raises(InputError):
            kb.press_chord("ctrl+shift+p", hold_ms=0)

    # Both pressed modifiers MUST be released in reverse order
    assert events == [
        ("down", "ctrl"),
        ("down", "shift"),
        ("up", "shift"),
        ("up", "ctrl"),
    ]


def test_toml_escaping_validation_and_ocr_language_validation(tmp_path: Path) -> None:
    # Reject TOML section-header injection in server_name
    with pytest.raises(ValueError):
        configure_harnesses(["codex"], server_name="ghosthand]\n[injected", home=tmp_path)

    # Verify TOML writer produces valid parseable TOML even when args contain quotes & backslashes
    toml_path = tmp_path / "config.toml"
    spec = HarnessSpec(
        id="codex",
        display_name="Codex",
        config_path=toml_path,
        root_key="mcp_servers",
        fmt="toml",
    )
    _upsert_toml_config(
        spec,
        "ghosthand",
        r'C:\Program Files\Python313\python.exe',
        ["-m", "ghosthand", "--allow-process", 'my"quoted\\app.exe'],
    )
    parsed = tomllib.loads(toml_path.read_text(encoding="utf-8"))
    assert parsed["mcp_servers"]["ghosthand"]["command"] == r"C:\Program Files\Python313\python.exe"
    assert parsed["mcp_servers"]["ghosthand"]["args"][-1] == 'my"quoted\\app.exe'

    # Reject malformed BCP-47 language strings before touching PowerShell WinRT worker
    ocr = WinRTOCREngine()
    try:
        with pytest.raises(OCRError):
            ocr.recognize(Image.new("RGB", (32, 32), (255, 255, 255)), language='en-US"; calc')
    finally:
        ocr.close()


def test_pruner_redacts_non_password_sensitive_fields_and_http_bind_guard() -> None:
    ref = Rect(left=0, top=0, right=1000, bottom=800)
    raw = [
        RawUIANode(1, None, 0, "Settings", "Window", "", "", None, ref, True, False, False, (), 1, ()),
        RawUIANode(
            2,
            1,
            1,
            "Anthropic API Key",
            "Edit",
            "apiKeyInput",
            "Edit",
            "sk-ant-secret-9999",
            Rect(left=50, top=80, right=350, bottom=120),
            True,
            False,
            False,
            ("Value",),
            1,
            (),
            is_password=False,
        ),
    ]
    pruned = prune_uia_nodes(raw, reference_bounds=ref)
    assert pruned[1].value == "***"

    # Unauthenticated streamable-http bind to 0.0.0.0 must be blocked by default
    remote_cfg = GhostHandConfig(transport="streamable-http", host="0.0.0.0")
    with pytest.raises(PolicyBlockedError):
        serve(remote_cfg)

