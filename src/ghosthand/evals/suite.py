"""Deterministic 10-case GhostHand Windows Computer-Use evaluation harness."""

from __future__ import annotations

import json
import tempfile
import time
from pathlib import Path

from PIL import Image, ImageDraw
from pydantic import BaseModel, Field

from ghosthand.background.controller import pack_key_lparam, pack_lparam_xy
from ghosthand.capture.som import render_som_overlay
from ghosthand.cdp.client import parse_cdp_ax_tree
from ghosthand.cdp.inspector import build_shadow_dom_query_js
from ghosthand.config import PolicyConfig
from ghosthand.errors import PolicyBlockedError, StaleStateError
from ghosthand.grounding.fusion import fuse_ocr_into_elements, resolve_text_target
from ghosthand.policy.guardian import HumanTakeoverError, HumanTakeoverGuardian
from ghosthand.policy.redactor import redact_sensitive_regions, scrub_secrets
from ghosthand.policy.rules import PolicyEngine
from ghosthand.state.store import StateStore
from ghosthand.types import (
    NormalizedPoint,
    OCRLine,
    OCRResult,
    Point,
    Rect,
    UIElement,
    UIStateSnapshot,
    WindowInfo,
)
from ghosthand.uia.patterns import read_element_text_pattern
from ghosthand.uia.pruner import format_ui_tree_text, prune_uia_nodes, reproject_elements
from ghosthand.uia.walker import RawUIANode
from ghosthand.vision.matcher import find_template_matches
from ghosthand.vision.zoom import render_zoom_crop, zoom_normalized_to_physical
from ghosthand.win32.dpi import normalized_to_physical_point, physical_to_normalized_point
from ghosthand.win32.launcher import compute_snap_rect


class EvalCaseResult(BaseModel):
    case_id: str
    category: str
    passed: bool
    elapsed_ms: float
    details: str


class EvalScorecard(BaseModel):
    total_cases: int
    passed_cases: int
    score_percent: float
    total_elapsed_ms: float
    cases: list[EvalCaseResult] = Field(default_factory=list)


def _run_case(case_id: str, category: str, fn: object) -> EvalCaseResult:
    t0 = time.perf_counter()
    try:
        detail = str(fn())  # type: ignore[operator]
        return EvalCaseResult(
            case_id=case_id,
            category=category,
            passed=True,
            elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            details=detail,
        )
    except Exception as exc:
        return EvalCaseResult(
            case_id=case_id,
            category=category,
            passed=False,
            elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            details=str(exc),
        )


def run_eval_suite() -> EvalScorecard:
    """Execute 10 deterministic Windows computer-use accuracy & safety evaluations."""
    t_all = time.perf_counter()
    cases: list[EvalCaseResult] = []

    def _c1_dpi() -> str:
        ref = Rect(left=-1920, top=0, right=1920, bottom=1080)
        p = Point(x=-960, y=540)
        norm = physical_to_normalized_point(p, ref)
        back = normalized_to_physical_point(norm, ref)
        assert norm == NormalizedPoint(x=250, y=500)
        assert abs(back.x - p.x) <= 1 and abs(back.y - p.y) <= 1
        return "Multi-monitor negative offset roundtrip error <= 1px"

    def _c2_uia_pruner() -> str:
        ref = Rect(left=0, top=0, right=1280, bottom=720)
        raw = [
            RawUIANode(1, None, 0, "Root", "Window", "", "", None, ref, True, False, False, (), 1, ()),
            RawUIANode(2, 1, 1, "", "Pane", "", "", None, ref, True, False, False, (), 1, ()),
            RawUIANode(3, 2, 2, "Run", "Button", "btnRun", "", None, Rect(left=10, top=10, right=90, bottom=40), True, False, False, ("Invoke",), 1, ()),
            RawUIANode(4, 2, 2, "Off", "Button", "btnOff", "", None, Rect(left=10, top=60, right=90, bottom=90), True, True, False, ("Invoke",), 1, ()),
        ]
        pruned = prune_uia_nodes(raw, reference_bounds=ref)
        assert [e.name for e in pruned] == ["Root", "Run"]
        assert pruned[1].som_id == 1
        return "Noise Pane & offscreen elements stripped; SoM assigned"

    def _c3_som() -> str:
        img = Image.new("RGB", (800, 600), (15, 23, 42))
        els = [
            UIElement(
                element_id=f"e{i}",
                som_id=i,
                name=f"B{i}",
                control_type="Button",
                bounds=Rect(left=40 + i * 20, top=100, right=120 + i * 20, bottom=140),
                center=Point(x=80 + i * 20, y=120),
                is_interactive=True,
            )
            for i in range(1, 15)
        ]
        out = render_som_overlay(img, els, reference_bounds=Rect(left=0, top=0, right=800, bottom=600))
        assert out.tobytes() != img.tobytes()
        return "14 overlapping badges rendered cleanly"

    def _c4_template_match() -> str:
        hay = Image.new("RGB", (300, 200), (20, 20, 30))
        d = ImageDraw.Draw(hay)
        d.rectangle([140, 80, 172, 112], fill=(240, 180, 40), outline=(255, 255, 255))
        d.ellipse([148, 88, 164, 104], fill=(16, 185, 129))
        needle = hay.crop((140, 80, 172, 112))
        hits = find_template_matches(hay, needle, threshold=0.9)
        assert hits and abs(hits[0].bounds.left - 140) <= 2 and abs(hits[0].bounds.top - 80) <= 2
        return f"Located icon at ({hits[0].bounds.left},{hits[0].bounds.top}) score={hits[0].score}"

    def _c5_zoom_inversion() -> str:
        img = Image.new("RGB", (1000, 800), (10, 10, 10))
        crop = Rect(left=200, top=100, right=400, bottom=300)
        z = render_zoom_crop(img, crop, reference_bounds=Rect(left=0, top=0, right=1000, bottom=800), zoom_factor=3.0)
        pt = zoom_normalized_to_physical(500, 500, z.crop_bounds)
        assert pt == Point(x=300, y=200)
        return "Zoom 3x grid sub-pixel inversion exact"

    def _c6_policy_guard() -> str:
        eng = PolicyEngine(PolicyConfig())
        w = WindowInfo(
            hwnd=1, pid=2, tid=3, title="1Password Vault", class_name="W",
            process_name="1Password.exe", executable_path="1Password.exe",
            bounds=Rect(left=0, top=0, right=500, bottom=400),
            is_visible=True, is_minimized=False, is_maximized=False, is_foreground=True, is_cloaked=False, z_order=0,
        )
        blocked = False
        try:
            eng.check_window(w, action="click")
        except PolicyBlockedError:
            blocked = True
        assert blocked
        return "Sensitive process 1Password.exe blocked"

    def _c7_state_staleness() -> str:
        store = StateStore()
        store.record(UIStateSnapshot(state_id=store.next_state_id(), timestamp_ms=int(time.time() * 1000), reference_bounds=Rect(left=0, top=0, right=100, bottom=100)))
        store.record(UIStateSnapshot(state_id=store.next_state_id(), timestamp_ms=int(time.time() * 1000), reference_bounds=Rect(left=0, top=0, right=100, bottom=100)))
        stale = False
        try:
            store.validate_state("st_0001", require_latest=True)
        except StaleStateError:
            stale = True
        assert stale
        return "Stale state_id st_0001 rejected"

    def _c8_background_packing() -> str:
        lp = pack_lparam_xy(120, 45)
        assert (lp & 0xFFFF) == 120 and ((lp >> 16) & 0xFFFF) == 45
        klp = pack_key_lparam(0x1C, extended=True, key_up=True)
        assert (klp & (1 << 24)) and (klp & (1 << 31))
        return "Win32 PostMessageW XY & key LPARAM bitfields verified"

    def _c9_cdp_shadow() -> str:
        js = build_shadow_dom_query_js("my-app >>> button.save", pierce_shadow=True)
        assert "shadowRoot" in js
        parsed = parse_cdp_ax_tree([{"nodeId": "1", "ignored": False, "role": {"value": "button"}, "name": {"value": "OK"}}])
        assert len(parsed) == 1 and parsed[0].role == "button"
        return "Shadow-DOM piercer & CDP AXTree parser verified"

    def _c10_harness_sync() -> str:
        from ghosthand.cli.harnesses import configure_harnesses

        with tempfile.TemporaryDirectory() as td:
            res = configure_harnesses(["opencode", "freebuff", "codex"], mode="uvx", home=Path(td))
            assert len(res) == 3 and all(r["written"] for r in res)
            oc = json.loads((Path(td) / ".config" / "opencode" / "opencode.json").read_text(encoding="utf-8"))
            assert "ghosthand" in oc["mcp"]
        return "OpenCode, Freebuff, Codex configs written cleanly"

    def _c11_coord_alignment() -> str:
        # Non-maximized window inside 1920x1080 desktop must reproject cleanly to full desktop bounds
        desktop = Rect(left=0, top=0, right=1920, bottom=1080)
        win_bounds = Rect(left=400, top=200, right=1200, bottom=800)
        raw = [
            RawUIANode(1, None, 0, "Win", "Window", "", "", None, win_bounds, True, False, False, (), 1, ()),
            RawUIANode(2, 1, 1, "OK", "Button", "ok", "", None, Rect(left=900, top=500, right=1020, bottom=580), True, False, False, ("Invoke",), 1, ()),
        ]
        pruned_win = prune_uia_nodes(raw, reference_bounds=win_bounds)
        reproj = reproject_elements(pruned_win, desktop)
        ok_el = reproj[1]
        assert ok_el.normalized_center == NormalizedPoint(x=500, y=500)
        return "Non-maximized window elements align 1:1 with desktop 0..1000 space"

    def _c12_ocr_fusion() -> str:
        ref = Rect(left=0, top=0, right=1000, bottom=1000)
        uia_el = UIElement(
            element_id="e1", som_id=1, name="File", control_type="Button",
            bounds=Rect(left=10, top=10, right=80, bottom=40), center=Point(x=45, y=25), is_interactive=True,
        )
        ocr = OCRResult(
            language="en-US",
            text="File\nAccept Canvas",
            lines=(
                OCRLine(text="File", bounds=Rect(left=12, top=12, right=78, bottom=38)),
                OCRLine(text="Accept Canvas", bounds=Rect(left=400, top=500, right=600, bottom=540)),
            ),
            available=True,
        )
        fused = fuse_ocr_into_elements([uia_el], ocr, reference_bounds=ref)
        assert len(fused) == 2 and fused[1].element_id == "ocr_1" and fused[1].som_id == 2
        snap = UIStateSnapshot(state_id="st_1", timestamp_ms=1, reference_bounds=ref, elements=tuple(fused), ocr=ocr)
        hit = resolve_text_target("Accept Canvas", snap)
        assert hit is not None and hit.source == "ocr" and hit.som_id == 2
        return "Non-overlapping OCR promoted to ocr_1 [#2] and resolved cleanly"

    def _c13_redaction() -> str:
        ref = Rect(left=0, top=0, right=400, bottom=200)
        img = Image.new("RGB", (400, 200), (240, 240, 240))
        pwd_el = UIElement(
            element_id="e1", som_id=1, name="Password", control_type="Edit",
            bounds=Rect(left=50, top=50, right=250, bottom=90), center=Point(x=150, y=70),
            is_password=True, is_interactive=True,
        )
        redacted, count = redact_sensitive_regions(img, [pwd_el], reference_bounds=ref)
        assert count == 1 and redacted.tobytes() != img.tobytes()
        scrubbed = scrub_secrets("Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9 key=sk-1234567890abcdefghij")
        assert "sk-123456" not in scrubbed and "[REDACTED]" in scrubbed
        return "Visual password box masked & API token scrubbed from logs"

    def _c14_delta_mode() -> str:
        from ghosthand.state.diff import diff_states
        ref = Rect(left=0, top=0, right=100, bottom=100)
        el = UIElement(element_id="e1", som_id=1, name="Go", control_type="Button", bounds=Rect(left=1, top=1, right=20, bottom=20), center=Point(x=10, y=10), is_interactive=True)
        s1 = UIStateSnapshot(state_id="st_1", timestamp_ms=1, reference_bounds=ref, elements=(el,))
        s2 = UIStateSnapshot(state_id="st_2", timestamp_ms=2, reference_bounds=ref, elements=(el,))
        d = diff_states(s1, s2)
        assert d.added_count == 0 and d.removed_count == 0 and d.changed_count == 0
        return "Unchanged snapshot delta correctly classified as zero diff"

    def _c15_snap_math() -> str:
        work = Rect(left=0, top=0, right=1920, bottom=1040)
        lh = compute_snap_rect(work, "left_half")
        rh = compute_snap_rect(work, "right_half")
        assert lh.width == 960 and rh.left == 960 and rh.right == 1920 and lh.bottom == 1040
        return "Left/right monitor work-area snap geometry exact"

    def _c16_human_guardian() -> str:
        g = HumanTakeoverGuardian(enabled=True, cursor_drift_px=50, grace_window_ms=100)
        g.mark_agent_action(Point(x=100, y=100))
        tripped = False
        try:
            g.check_takeover(
                observed_pos=Point(x=300, y=100),
                observed_input_tick=0,
                now_wall_ms=int(time.time() * 1000) + 500,
            )
        except HumanTakeoverError:
            tripped = True
        assert tripped and g.is_paused
        g.resume()
        assert not g.is_paused
        return "Guardian auto-yielded on 200px physical mouse takeover & resumed"

    def _c17_content_only() -> str:
        ref = Rect(left=0, top=0, right=1280, bottom=800)
        raw = [
            RawUIANode(1, None, 0, "Chrome", "Window", "", "Chrome_WidgetWin_1", None, ref, True, False, False, (), 1, ()),
            RawUIANode(2, 1, 1, "Reload", "Button", "reload", "", None, Rect(left=10, top=10, right=40, bottom=40), True, False, False, ("Invoke",), 1, ()),
            RawUIANode(3, 1, 1, "Tabs", "TabItem", "tab1", "", None, Rect(left=50, top=10, right=200, bottom=40), True, False, False, (), 1, ()),
            RawUIANode(4, 1, 1, "Buy Now", "Button", "buy", "", None, Rect(left=300, top=300, right=450, bottom=350), True, False, False, ("Invoke",), 1, ()),
        ]
        pruned = prune_uia_nodes(raw, reference_bounds=ref, content_only=True)
        assert [e.name for e in pruned] == ["Chrome", "Buy Now"]
        return "Browser toolbar/tab chrome stripped in content_only mode"

    def _c18_folded_outline() -> str:
        els = [
            UIElement(
                element_id=f"e{i}", som_id=i, name=f"Item {i}", control_type="Button",
                bounds=Rect(left=10, top=10 * i, right=90, bottom=10 * i + 20),
                center=Point(x=50, y=10 * i + 10), is_interactive=True,
            )
            for i in range(1, 12)
        ]
        txt = format_ui_tree_text(els, max_lines=5)
        assert "6 more elements folded, 6 interactive" in txt
        return "Overflow elements folded with interactive count hint"

    def _c19_password_text_guard() -> str:
        pwd = UIElement(
            element_id="e1", som_id=1, name="Password", control_type="Edit",
            bounds=Rect(left=0, top=0, right=100, bottom=30), center=Point(x=50, y=15),
            is_password=True, is_interactive=True,
        )
        val, method = read_element_text_pattern(pwd)
        assert val == "***" and method == "redacted.password"
        return "TextPattern refuses to leak password element content"

    def _c20_act_batch_flow() -> str:
        from ghosthand.config import GhostHandConfig
        from ghosthand.mcp.tools import GhostHandRuntime, register_tools
        from mcp.server.mcpserver import MCPServer

        with tempfile.TemporaryDirectory() as td:
            cfg = GhostHandConfig()
            cfg.policy.dry_run = True
            cfg.session.directory = Path(td)
            rt = GhostHandRuntime.create(cfg)
            try:
                ref = Rect(left=0, top=0, right=1000, bottom=1000)
                s1 = UIStateSnapshot(state_id=rt.store.next_state_id(), timestamp_ms=int(time.time() * 1000), reference_bounds=ref)
                rt.store.record(s1)
                rt.observer.observe = lambda **_: rt.store.record(  # type: ignore[method-assign]
                    UIStateSnapshot(state_id=rt.store.next_state_id(), timestamp_ms=int(time.time() * 1000), reference_bounds=ref)
                )
                srv = MCPServer(name="eval-tmp")
                names = register_tools(srv, rt)
                assert "act_batch" in names and "inspect_element" in names and len(names) == 44
            finally:
                rt.stop_background()
        return "All 44 MCP tools including act_batch & inspect_element registered"

    cases.append(_run_case("eval_01_dpi_math", "coordinates", _c1_dpi))
    cases.append(_run_case("eval_02_uia_pruning", "grounding", _c2_uia_pruner))
    cases.append(_run_case("eval_03_som_render", "vision", _c3_som))
    cases.append(_run_case("eval_04_template_match", "vision", _c4_template_match))
    cases.append(_run_case("eval_05_zoom_inversion", "vision", _c5_zoom_inversion))
    cases.append(_run_case("eval_06_policy_block", "safety", _c6_policy_guard))
    cases.append(_run_case("eval_07_state_staleness", "state", _c7_state_staleness))
    cases.append(_run_case("eval_08_bg_lparam", "background", _c8_background_packing))
    cases.append(_run_case("eval_09_cdp_shadow", "browser", _c9_cdp_shadow))
    cases.append(_run_case("eval_10_harness_init", "harnesses", _c10_harness_sync))
    cases.append(_run_case("eval_11_coord_alignment", "coordinates", _c11_coord_alignment))
    cases.append(_run_case("eval_12_ocr_uia_fusion", "grounding", _c12_ocr_fusion))
    cases.append(_run_case("eval_13_password_redaction", "safety", _c13_redaction))
    cases.append(_run_case("eval_14_delta_compression", "state", _c14_delta_mode))
    cases.append(_run_case("eval_15_window_snap_math", "windows", _c15_snap_math))
    cases.append(_run_case("eval_16_human_guardian", "safety", _c16_human_guardian))
    cases.append(_run_case("eval_17_content_only_chrome", "grounding", _c17_content_only))
    cases.append(_run_case("eval_18_folded_outline", "grounding", _c18_folded_outline))
    cases.append(_run_case("eval_19_password_text_guard", "safety", _c19_password_text_guard))
    cases.append(_run_case("eval_20_full_44_tools", "mcp", _c20_act_batch_flow))

    passed = sum(1 for c in cases if c.passed)
    return EvalScorecard(
        total_cases=len(cases),
        passed_cases=passed,
        score_percent=round(passed * 100.0 / max(1, len(cases)), 1),
        total_elapsed_ms=round((time.perf_counter() - t_all) * 1000.0, 2),
        cases=cases,
    )
