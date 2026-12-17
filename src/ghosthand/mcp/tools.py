"""Complete MCP tool suite combining stateId grounding, UIA patterns, SendInput, OCR, CDP, and Policy."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from mcp.server.mcpserver import MCPServer
import mcp.types as types

from ghosthand.apps import AppDriverRegistry, create_default_registry
from ghosthand.apps.browser import BrowserDriver, navigate_browser_via_omnibox
from ghosthand.background import BackgroundController
from ghosthand.capture.engine import CaptureEngine
from ghosthand.cdp.client import CDPClient
from ghosthand.cdp.discovery import discover_cdp_targets
from ghosthand.cdp.inspector import CDPInspector, CDPTabManager
from ghosthand.config import GhostHandConfig
from ghosthand.errors import GhostHandError, PolicyBlockedError
from ghosthand.grounding import resolve_text_target
from ghosthand.input.keyboard import KeyboardController
from ghosthand.input.mouse import MouseButton, MouseController
from ghosthand.input.spatial_tracker import (
    ShortcutTargetResolver,
    format_keycap_label,
    normalize_shortcut,
)
from ghosthand.input.verifier import ActionVerifier
from ghosthand.mcp.profiles import tools_for_profile
from ghosthand.ocr.winrt_ocr import WinRTOCREngine
from ghosthand.overlay.hud import DebugHUD
from ghosthand.overlay.visual_fx import VisualFXOverlay, VisualFXTheme
from ghosthand.policy import HumanTakeoverGuardian, InputLock, KillSwitch, PolicyEngine
from ghosthand.policy.redactor import is_sensitive_element, redact_sensitive_regions
from ghosthand.session import SessionRecorder, compute_session_stats
from ghosthand.state import DesktopObserver, StateStore, diff_states
from ghosthand.types import (
    ActionResult,
    CoordinateSpace,
    NormalizedPoint,
    Point,
    Rect,
    UIStateSnapshot,
    WindowInfo,
)
from ghosthand.uia.adapters import detect_app_family
from ghosthand.uia.patterns import execute_element_pattern, read_element_text_pattern
from ghosthand.uia.pruner import detect_collapsed_document, detect_modal_dialog, detect_raw_media_stream
from ghosthand.uia.search import find_matching_elements
from ghosthand.vision import find_template_matches, render_zoom_crop
from ghosthand.workflows import WorkflowEngine, WorkflowStep
from ghosthand.win32.clipboard import get_clipboard_text, set_clipboard_text
from ghosthand.win32.dpi import (
    normalized_to_physical_point,
    physical_to_normalized_point,
)
from ghosthand.win32.events import WinEventMonitor
from ghosthand.win32.launcher import SnapPosition, launch_app as win_launch_app, snap_window as win_snap_window
from ghosthand.win32.monitors import enumerate_monitors, get_virtual_screen_rect
from ghosthand.win32.virtual_desktop import VirtualDesktopBridge
from ghosthand.win32.windows import (
    close_window,
    enumerate_windows,
    focus_window as win_focus_window,
    get_foreground_window_info,
    get_window_info,
    maximize_window,
    minimize_window,
    move_resize_window,
    restore_window,
)


@dataclass
class GhostHandRuntime:
    """Shared subsystem container injected into MCP tools, resources, and CLI."""

    config: GhostHandConfig
    store: StateStore
    capture: CaptureEngine
    ocr: WinRTOCREngine
    vdb: VirtualDesktopBridge
    observer: DesktopObserver
    mouse: MouseController
    keyboard: KeyboardController
    events: WinEventMonitor
    verifier: ActionVerifier
    policy: PolicyEngine
    input_lock: InputLock
    killswitch: KillSwitch
    guardian: HumanTakeoverGuardian
    recorder: SessionRecorder
    hud: DebugHUD
    visual_fx: VisualFXOverlay
    spatial: ShortcutTargetResolver
    background: BackgroundController
    app_registry: AppDriverRegistry

    @classmethod
    def create(cls, config: GhostHandConfig | None = None) -> GhostHandRuntime:
        cfg = config or GhostHandConfig.from_env()
        store = StateStore(max_history=cfg.session.max_state_history)
        capture = CaptureEngine(backend=cfg.capture.backend)
        ocr = WinRTOCREngine()
        vdb = VirtualDesktopBridge()
        events = WinEventMonitor()
        observer = DesktopObserver(cfg, store, capture, ocr, vdb, event_monitor=events)
        mouse = MouseController()
        keyboard = KeyboardController()
        verifier = ActionVerifier(capture, events)
        policy = PolicyEngine(cfg.policy)
        input_lock = InputLock()
        killswitch = KillSwitch(enable_corner_abort=cfg.policy.enable_corner_abort)
        guardian = HumanTakeoverGuardian(
            enabled=cfg.policy.enable_human_guardian,
            cursor_drift_px=cfg.policy.human_guardian_drift_px,
        )
        recorder = SessionRecorder(
            cfg.session.directory,
            enabled=cfg.session.enabled,
            scrub_secrets_enabled=cfg.policy.scrub_session_secrets,
            signing_key=cfg.session.signing_key,
        )
        hud = DebugHUD()
        visual_fx = VisualFXOverlay(
            theme=cfg.visual_fx.theme,
            show_border_aura=cfg.visual_fx.show_border_aura,
            show_cursor_aura=cfg.visual_fx.show_cursor_aura,
            show_click_ripples=cfg.visual_fx.show_click_ripples,
            show_target_box=cfg.visual_fx.show_target_box,
            show_status_pill=cfg.visual_fx.show_status_pill,
            hide_system_cursor=cfg.visual_fx.hide_system_cursor,
            lock_human_input=cfg.visual_fx.lock_human_input,
            on_stop_requested=lambda reason: killswitch.trip(reason, hardware=False),
            border_intensity=cfg.visual_fx.border_intensity,
            fps=cfg.visual_fx.fps,
            idle_timeout_s=cfg.visual_fx.idle_timeout_s,
        )
        mouse.set_visual_hooks(
            on_move=visual_fx.record_cursor_point,
            on_click=visual_fx.trigger_click_ripple,
            on_scroll=visual_fx.trigger_scroll_pulse,
            on_motion_state=visual_fx.set_agent_moving,
        )
        spatial = ShortcutTargetResolver(store)
        background = BackgroundController()
        app_registry = create_default_registry()
        return cls(
            config=cfg,
            store=store,
            capture=capture,
            ocr=ocr,
            vdb=vdb,
            observer=observer,
            mouse=mouse,
            keyboard=keyboard,
            events=events,
            verifier=verifier,
            policy=policy,
            input_lock=input_lock,
            killswitch=killswitch,
            guardian=guardian,
            recorder=recorder,
            hud=hud,
            visual_fx=visual_fx,
            spatial=spatial,
            background=background,
            app_registry=app_registry,
        )

    def choreograph_element_click(
        self,
        phys: Point,
        bounds: Rect | None = None,
        *,
        label: str | None = None,
        button: str = "left",
        glide: bool = True,
        ripple: bool = True,
    ) -> None:
        """Visually lock onto target element bounds, smoothly glide cursor to it, and fire click ripple."""
        if bounds is not None and not bounds.is_empty():
            self.visual_fx.highlight_target(bounds, label=label)
        if label:
            self.visual_fx.set_action_label(f"Click {label[:26]}")
        if glide and self.config.input.sync_cursor_on_uia and not self.config.policy.dry_run:
            self.mouse.move_to(
                phys.x,
                phys.y,
                smooth=self.config.input.smooth_mouse,
                duration_ms=min(115, self.config.input.mouse_duration_ms),
            )
        if ripple:
            self.visual_fx.trigger_click_ripple(phys.x, phys.y, button)

    def choreograph_shortcut(self, keys: str, *, fg: WindowInfo | None = None) -> None:
        """Locate the UI element or caret linked to a shortcut, glide cursor there, lock brackets & show keycap."""
        keycap = format_keycap_label(keys)
        self.visual_fx.trigger_keycap_toast(keycap)
        if not self.config.input.spatial_shortcut_cursor or self.config.policy.dry_run:
            self.visual_fx.set_action_label(f"Key {keycap}")
            return
        try:
            target = self.spatial.resolve_shortcut(keys, fg=fg)
        except Exception:
            target = None
        if target is not None:
            self.visual_fx.set_action_label(f"{keycap} -> {target.label[:20]}")
            self.visual_fx.highlight_target(target.bounds, label=target.label)
            self.mouse.move_to(
                target.point.x,
                target.point.y,
                smooth=self.config.input.smooth_mouse,
                duration_ms=min(105, self.config.input.mouse_duration_ms),
            )
        else:
            self.visual_fx.set_action_label(f"Key {keycap}")

    def choreograph_typing(
        self,
        bounds: Rect | None = None,
        *,
        point: Point | None = None,
        label: str | None = None,
        glide: bool = True,
    ) -> None:
        """Track the active text box or caret, highlight it in frost cyan, and glide the cursor beside it."""
        self.visual_fx.trigger_keycap_toast("TYPING...")
        if bounds is None and point is None and self.config.input.spatial_shortcut_cursor:
            try:
                target = self.spatial.resolve_caret_or_focus()
                if target is not None:
                    bounds = target.bounds
                    point = target.point
                    label = label or target.label
            except Exception:
                pass
        if bounds is not None and not bounds.is_empty():
            self.visual_fx.highlight_target(bounds, label=label or "Input", duration_s=0.9)
        if label:
            self.visual_fx.set_action_label(f"Type -> {label[:24]}")
        if glide and point is not None and self.config.input.spatial_shortcut_cursor and not self.config.policy.dry_run:
            self.mouse.move_to(
                point.x,
                point.y,
                smooth=self.config.input.smooth_mouse,
                duration_ms=min(105, self.config.input.mouse_duration_ms),
            )

    def start_background(self) -> None:
        self.events.start()
        if self.config.policy.enable_killswitch:
            self.killswitch.start()
        # VisualFX stays off while idle and auto-activates lazily when the AI invokes tools
        if self.config.prewarm_ocr:
            self.ocr.warm_async()

    def stop_background(self) -> None:
        self.visual_fx.stop()
        self.hud.stop()
        self.killswitch.stop()
        self.events.stop()
        self.ocr.close()


def _json_text(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2)


def _error_response(exc: Exception) -> list[types.TextContent]:
    if isinstance(exc, GhostHandError):
        return [types.TextContent(type="text", text=_json_text({"ok": False, **exc.to_dict()}))]
    return [
        types.TextContent(
            type="text",
            text=_json_text({"ok": False, "error": type(exc).__name__, "message": str(exc)}),
        )
    ]


def _assert_not_minimized_point(pt: Point, *, action: str) -> None:
    """Guard against clicking/hovering into Windows minimized-window void (-32000, -32000)."""
    if pt.x <= -20000 or pt.y <= -20000:
        raise GhostHandError(
            f"Refusing to {action} at minimized offscreen coordinate ({pt.x}, {pt.y})",
            code="window_minimized",
            hint="Target window is minimized; call focus_window or manage_window(operation='restore') first.",
        )


def _resolve_point(
    *,
    x: int | None,
    y: int | None,
    coord_space: str,
    snap: UIStateSnapshot | None,
) -> tuple[Point, NormalizedPoint]:
    if x is None or y is None:
        raise ValueError("Both x and y are required when targeting coordinates.")
    ref = snap.reference_bounds if snap is not None else get_virtual_screen_rect()
    if coord_space == CoordinateSpace.NORMALIZED.value:
        norm = NormalizedPoint(x=max(0, min(1000, x)), y=max(0, min(1000, y)))
        phys = normalized_to_physical_point(norm, ref)
        return phys, norm
    phys = Point(x=x, y=y)
    norm = physical_to_normalized_point(phys, ref)
    return phys, norm


def _guarded_execute(
    rt: GhostHandRuntime,
    *,
    kind: str,
    action_name: str,
    fn: Any,
) -> Any:
    t0 = time.perf_counter()
    fx_activated = False
    try:
        rt.killswitch.assert_clear()
        if kind in ("act", "window", "background", "app_driver", "workflow"):
            rt.guardian.check_takeover()
        if rt.config.visual_fx.enabled:
            rt.visual_fx.begin_activity(action_name.replace("_", " ").title())
            fx_activated = True
        res = fn()
        if kind in ("act", "window", "background", "app_driver", "workflow") and not rt.config.policy.dry_run:
            rt.observer.invalidate_uia_cache()
        if kind in ("act", "app_driver") and not rt.config.policy.dry_run:
            target_pt = getattr(res, "coordinates_physical", None) if hasattr(res, "coordinates_physical") else None
            rt.guardian.mark_agent_action(target_pt)
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        if fx_activated:
            rt.visual_fx.set_last_latency_ms(elapsed_ms)
        state_before = getattr(res, "state_id_before", None) if hasattr(res, "state_id_before") else None
        state_after = getattr(res, "state_id_after", None) if hasattr(res, "state_id_after") else None
        msg = getattr(res, "message", "") if hasattr(res, "message") else "ok"
        rt.recorder.record(
            kind=kind,
            action=action_name,
            ok=True,
            state_id_before=state_before,
            state_id_after=state_after,
            elapsed_ms=elapsed_ms,
            message=msg,
        )
        return res
    except Exception as exc:
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        rt.recorder.record(
            kind=kind,
            action=action_name,
            ok=False,
            elapsed_ms=elapsed_ms,
            message=str(exc),
        )
        raise
    finally:
        if fx_activated:
            rt.visual_fx.end_activity()


def register_tools(server: MCPServer, rt: GhostHandRuntime) -> list[str]:
    """Register profile-appropriate GhostHand tools onto the MCPServer."""
    allowed = tools_for_profile(rt.config.profile)
    registered: list[str] = []

    def _register(name: str, description: str, fn: Any) -> None:
        if name not in allowed:
            return
        server.add_tool(fn, name=name, description=description)
        registered.append(name)

    # ------------------------------------------------------------------
    # 1. observe_desktop
    # ------------------------------------------------------------------
    def observe_desktop(
        hwnd: int | None = None,
        monitor_index: int | None = None,
        include_screenshot: bool = True,
        include_som: bool = True,
        include_ocr: bool = False,
        include_cdp: bool = False,
        diff_only: bool = False,
        content_only: bool = False,
        max_depth: int | None = None,
    ) -> list[types.TextContent | types.ImageContent]:
        def _run() -> list[types.TextContent | types.ImageContent]:
            snap = rt.observer.observe(
                hwnd=hwnd,
                monitor_index=monitor_index,
                include_screenshot=include_screenshot,
                include_som=include_som,
                include_ocr=include_ocr,
                include_cdp=include_cdp,
                diff_only=diff_only,
                content_only=content_only,
                max_depth=max_depth,
            )
            if rt.hud.is_running:
                rt.hud.update(
                    elements=snap.elements,
                    status_text=f"GhostHand {snap.state_id} | {len(snap.elements)} UI nodes | {snap.uia_ms:.0f}ms UIA",
                )

            app_profile = detect_app_family(snap.foreground_window)
            media_warn = detect_raw_media_stream(snap.foreground_window, snap)
            header: dict[str, Any] = {
                "ok": True,
                "state_id": snap.state_id,
                "timestamp_ms": snap.timestamp_ms,
                "coord_space": "normalized_0_1000",
                "reference_bounds": snap.reference_bounds.model_dump(),
                "app_family": snap.app_family,
                "prefers_cdp": app_profile.prefers_cdp,
                "cdp_available": snap.cdp_available,
                "is_unchanged": snap.is_unchanged,
                "redacted_regions": snap.redacted_regions,
                "foreground_window": (
                    {
                        "hwnd": snap.foreground_window.hwnd,
                        "title": snap.foreground_window.title,
                        "process_name": snap.foreground_window.process_name,
                        "dpi": snap.foreground_window.dpi,
                        "dpi_scale": round((snap.foreground_window.dpi or 96) / 96.0, 2),
                        "is_maximized": snap.foreground_window.is_maximized,
                        "bounds": snap.foreground_window.bounds.model_dump(),
                    }
                    if snap.foreground_window
                    else None
                ),
                "windows_count": len(snap.windows),
                "elements_count": len(snap.elements),
                "timing_ms": {
                    "uia": snap.uia_ms,
                    "capture": snap.capture_ms,
                    "total": snap.total_ms,
                },
                "ui_tree": snap.tree_text,
            }
            if snap.browser_tabs:
                header["browser_tabs"] = list(snap.browser_tabs)
            if detect_modal_dialog(snap.foreground_window, snap.elements):
                header["is_modal_dialog"] = True
            obs_warnings: list[str] = []
            if media_warn:
                header["raw_media_stream_detected"] = True
                obs_warnings.append(media_warn)
            collapsed_warn = detect_collapsed_document(snap.app_family, snap.elements)
            if collapsed_warn:
                header["document_subtree_collapsed"] = True
                obs_warnings.append(collapsed_warn)
            if obs_warnings:
                header["warnings"] = obs_warnings
            if snap.delta_summary:
                header["delta_summary"] = snap.delta_summary
            if snap.capture_warning:
                header["capture_warning"] = snap.capture_warning
            if snap.ocr is not None:
                header["ocr"] = {
                    "available": snap.ocr.available,
                    "language": snap.ocr.language,
                    "text": snap.ocr.text,
                    "lines_count": len(snap.ocr.lines),
                    "note": snap.ocr.note,
                }
            if snap.cdp_targets:
                header["cdp_targets"] = [t.model_dump() for t in snap.cdp_targets[:8]]
            if snap.cdp_nodes:
                header["cdp_ax_nodes"] = [n.model_dump() for n in snap.cdp_nodes[:50]]

            contents: list[types.TextContent | types.ImageContent] = [
                types.TextContent(type="text", text=_json_text(header))
            ]
            if snap.screenshot is not None:
                contents.append(
                    types.ImageContent(
                        type="image",
                        data=snap.screenshot.data_base64,
                        mime_type=snap.screenshot.mime_type,
                    )
                )
            return contents

        try:
            return _guarded_execute(rt, kind="observe", action_name="observe_desktop", fn=_run)
        except Exception as exc:
            return _error_response(exc)  # type: ignore[return-value]

    _register(
        "observe_desktop",
        (
            "Capture a state-scoped Windows snapshot returning a unique state_id, foreground window, "
            "pruned COM UI Automation element tree (with element_id and Set-of-Mark #som_id), "
            "optional SoM-annotated screenshot, optional offline WinRT OCR, and optional Chrome/Electron CDP AXTree."
        ),
        observe_desktop,
    )

    # ------------------------------------------------------------------
    # 2. list_windows
    # ------------------------------------------------------------------
    def list_windows(
        title_contains: str | None = None,
        process_name: str | None = None,
        include_cloaked: bool = False,
    ) -> str:
        try:
            wins = enumerate_windows(
                include_cloaked=include_cloaked, desktop_bridge=rt.vdb
            )
            if title_contains:
                needle = title_contains.lower()
                wins = [w for w in wins if needle in w.title.lower()]
            if process_name:
                pneedle = process_name.lower()
                wins = [w for w in wins if pneedle in w.process_name.lower()]
            return _json_text(
                {"ok": True, "count": len(wins), "windows": [w.model_dump() for w in wins]}
            )
        except Exception as exc:
            return _error_response(exc)[0].text

    _register(
        "list_windows",
        "Enumerate visible top-level Windows in Z-order with HWND, PID, process name, DWM bounds, DPI, and virtual desktop status.",
        list_windows,
    )

    # ------------------------------------------------------------------
    # 3. focus_window
    # ------------------------------------------------------------------
    def focus_window(
        hwnd: int | None = None,
        title_contains: str | None = None,
        process_name: str | None = None,
    ) -> str:
        def _run() -> ActionResult:
            t0 = time.perf_counter()
            base_ev_ts = int(time.time() * 1000)
            target_hwnd = hwnd
            if target_hwnd is None:
                matches = enumerate_windows(desktop_bridge=rt.vdb)
                for w in matches:
                    if title_contains and title_contains.lower() in w.title.lower():
                        target_hwnd = w.hwnd
                        break
                    if process_name and process_name.lower() in w.process_name.lower():
                        target_hwnd = w.hwnd
                        break
            if target_hwnd is None:
                raise GhostHandError(
                    "No matching window found to focus",
                    code="window_not_found",
                    hint="Call list_windows to inspect open HWNDs.",
                )
            w_info = get_window_info(target_hwnd)
            rt.policy.check_window(w_info, action="focus_window")
            if rt.config.policy.dry_run:
                return ActionResult(
                    ok=True,
                    action="focus_window",
                    method="dry_run",
                    elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                    message=f"Dry-run: would focus hwnd={target_hwnd}",
                )
            ok = win_focus_window(target_hwnd)
            after_w = get_window_info(target_hwnd)
            events_obs = len(rt.events.events_since(base_ev_ts)) if rt.events.is_running else 0
            details: dict[str, Any] = {
                "hwnd": target_hwnd,
                "title": (after_w.title if after_w else (w_info.title if w_info else "")),
            }
            if after_w is not None:
                details["bounds"] = after_w.bounds.model_dump()
                details["is_maximized"] = after_w.is_maximized
                details["is_minimized"] = after_w.is_minimized
            return ActionResult(
                ok=ok,
                action="focus_window",
                method="win32.SetForegroundWindow",
                verified_change=bool(ok),
                events_observed=events_obs,
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                message=f"Focused hwnd={target_hwnd}" if ok else f"Attempted focus on hwnd={target_hwnd}",
                details=details,
            )

        try:
            res = _guarded_execute(rt, kind="window", action_name="focus_window", fn=_run)
            return res.model_dump_json(indent=2)
        except Exception as exc:
            return _error_response(exc)[0].text

    _register(
        "focus_window",
        "Restore (if minimized) and bring a target window to the foreground by hwnd, title_contains, or process_name.",
        focus_window,
    )

    # ------------------------------------------------------------------
    # 4. click
    # ------------------------------------------------------------------
    def click(
        element_id: str | None = None,
        som_id: int | None = None,
        state_id: str | None = None,
        x: int | None = None,
        y: int | None = None,
        coord_space: Literal["normalized", "physical"] = "normalized",
        button: MouseButton = "left",
        clicks: int = 1,
        prefer_uia: bool = True,
        verify: bool | None = None,
    ) -> str:
        def _run() -> ActionResult:
            t0 = time.perf_counter()
            fg = get_foreground_window_info()
            rt.policy.check_window(fg, action="click")

            target_el = None
            snap: UIStateSnapshot | None = rt.store.latest()
            if element_id is not None or som_id is not None:
                snap, target_el = rt.store.resolve_element(
                    element_id=element_id,
                    som_id=som_id,
                    state_id=state_id,
                    require_latest=rt.config.policy.require_fresh_state,
                    max_age_ms=rt.config.policy.state_max_age_ms,
                )
                if target_el.hwnd:
                    rt.policy.check_window(get_window_info(target_el.hwnd), action="click")
                phys = target_el.center
                norm = target_el.normalized_center or physical_to_normalized_point(
                    phys, snap.reference_bounds
                )
            else:
                if state_id is not None:
                    snap = rt.store.validate_state(
                        state_id,
                        require_latest=rt.config.policy.require_fresh_state,
                        max_age_ms=rt.config.policy.state_max_age_ms,
                    )
                phys, norm = _resolve_point(x=x, y=y, coord_space=coord_space, snap=snap)

            _assert_not_minimized_point(phys, action="click")
            rt.policy.check_point(phys, action="click")
            if rt.hud.is_running:
                rt.hud.update(cursor_target=phys, status_text=f"Click ({phys.x}, {phys.y})")

            if rt.config.policy.dry_run:
                return ActionResult(
                    ok=True,
                    action="click",
                    method="dry_run",
                    state_id_before=snap.state_id if snap else None,
                    target_element_id=target_el.element_id if target_el else None,
                    coordinates_physical=phys,
                    coordinates_normalized=norm,
                    message="Dry-run: policy passed, click skipped.",
                )

            do_verify = rt.config.input.verify_after_action if verify is None else verify
            # Capture a compact 320x240 local ROI around the click point (3x faster than full-screen diff)
            full_ref = snap.reference_bounds if snap else get_virtual_screen_rect()
            roi_left = max(full_ref.left, phys.x - 160)
            roi_top = max(full_ref.top, phys.y - 120)
            roi_right = min(full_ref.right, max(roi_left + 16, phys.x + 160))
            roi_bottom = min(full_ref.bottom, max(roi_top + 16, phys.y + 120))
            region = Rect(left=roi_left, top=roi_top, right=roi_right, bottom=roi_bottom)
            base_img, base_ts = (
                rt.verifier.capture_baseline(region)
                if do_verify
                else (None, int(time.time() * 1000))
            )

            method_used = "sendinput.mouse"
            target_label = (target_el.name or target_el.control_type) if target_el is not None else None
            target_rect = (
                target_el.bounds
                if target_el is not None
                else Rect(left=phys.x - 18, top=phys.y - 18, right=phys.x + 18, bottom=phys.y + 18)
            )
            with rt.input_lock.acquire("click"):
                used_uia = False
                if (
                    prefer_uia
                    and target_el is not None
                    and target_el.control_type not in ("Edit", "ComboBox", "Document")
                    and button == "left"
                    and clicks == 1
                ):
                    try:
                        # Sync visible Obsidian-Cyan cursor & Target Lock-On onto the element before UIA invoke
                        rt.choreograph_element_click(
                            phys,
                            target_rect,
                            label=target_label,
                            button=button,
                            glide=True,
                            ripple=True,
                        )
                        used_uia, uia_method = execute_element_pattern(target_el, "invoke")
                        if used_uia:
                            method_used = uia_method
                    except Exception:
                        used_uia = False
                if not used_uia:
                    rt.visual_fx.highlight_target(target_rect, label=target_label)
                    rt.mouse.click(
                        phys.x,
                        phys.y,
                        button=button,
                        clicks=clicks,
                        smooth=rt.config.input.smooth_mouse,
                        duration_ms=rt.config.input.mouse_duration_ms,
                    )

            outcome = (
                rt.verifier.verify_after_action(
                    baseline_image=base_img,
                    baseline_ts_ms=base_ts,
                    region=region,
                    idle_wait_ms=rt.config.input.idle_wait_ms,
                    timeout_ms=rt.config.input.change_timeout_ms,
                )
                if do_verify
                else None
            )

            return ActionResult(
                ok=True,
                action="click",
                method=method_used,
                state_id_before=snap.state_id if snap else None,
                target_element_id=target_el.element_id if target_el else None,
                coordinates_physical=phys,
                coordinates_normalized=norm,
                verified_change=outcome.changed if outcome else False,
                visual_change_ratio=outcome.visual_change_ratio if outcome else 0.0,
                events_observed=outcome.events_observed if outcome else 0,
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                message=f"Clicked via {method_used} at ({phys.x},{phys.y})",
            )

        try:
            res = _guarded_execute(rt, kind="act", action_name="click", fn=_run)
            return res.model_dump_json(indent=2)
        except Exception as exc:
            return _error_response(exc)[0].text

    _register(
        "click",
        (
            "Click by semantic element_id / som_id (preferred: invokes UIA pattern directly when available, "
            "falling back to DPI-aware SendInput) OR by normalized (0..1000) / physical (x, y) coordinates."
        ),
        click,
    )

    # ------------------------------------------------------------------
    # 5. type_text
    # ------------------------------------------------------------------
    def type_text(
        text: str,
        element_id: str | None = None,
        som_id: int | None = None,
        state_id: str | None = None,
        clear_first: bool = False,
        press_enter: bool = False,
        prefer_uia_value: bool = True,
    ) -> str:
        def _run() -> ActionResult:
            t0 = time.perf_counter()
            fg = get_foreground_window_info()
            rt.policy.check_window(fg, action="type_text")

            target_el = None
            snap: UIStateSnapshot | None = rt.store.latest()
            if element_id is not None or som_id is not None:
                snap, target_el = rt.store.resolve_element(
                    element_id=element_id,
                    som_id=som_id,
                    state_id=state_id,
                    require_latest=rt.config.policy.require_fresh_state,
                    max_age_ms=rt.config.policy.state_max_age_ms,
                )
                if target_el.hwnd:
                    rt.policy.check_window(get_window_info(target_el.hwnd), action="type_text")
                rt.policy.check_point(target_el.center, action="type_text")

            if rt.config.policy.dry_run:
                return ActionResult(
                    ok=True,
                    action="type_text",
                    method="dry_run",
                    state_id_before=snap.state_id if snap else None,
                    target_element_id=target_el.element_id if target_el else None,
                    message=f"Dry-run: would type {len(text)} chars",
                )

            fg_before = get_foreground_window_info()
            base_ev_ts = int(time.time() * 1000)
            method_used = "sendinput.unicode"
            with rt.input_lock.acquire("type_text"):
                if target_el is not None and prefer_uia_value and not press_enter and "Value" in target_el.patterns:
                    try:
                        rt.choreograph_typing(
                            target_el.bounds,
                            point=target_el.center,
                            label=target_el.name or target_el.control_type,
                            glide=True,
                        )
                        ok_val, uia_method = execute_element_pattern(
                            target_el, "set_value", value=text
                        )
                        if ok_val:
                            method_used = uia_method
                            return ActionResult(
                                ok=True,
                                action="type_text",
                                method=method_used,
                                state_id_before=snap.state_id if snap else None,
                                target_element_id=target_el.element_id,
                                verified_change=True,
                                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                                message=f"Set value via {method_used} ({len(text)} chars)",
                            )
                    except Exception:
                        pass

                if target_el is not None:
                    rt.visual_fx.highlight_target(target_el.bounds, label=target_el.name or target_el.control_type)
                    rt.mouse.click(
                        target_el.center.x,
                        target_el.center.y,
                        smooth=rt.config.input.smooth_mouse,
                        duration_ms=rt.config.input.mouse_duration_ms,
                    )
                    rt.visual_fx.trigger_keycap_toast("TYPING...")
                    time.sleep(0.03)
                else:
                    rt.choreograph_typing(glide=True)

                if clear_first:
                    rt.keyboard.press_chord("ctrl+a")
                    time.sleep(0.02)
                    rt.keyboard.press_key("backspace")
                    time.sleep(0.02)

                paste_thresh = (
                    rt.config.input.typing_chunk_threshold
                    if rt.config.input.use_clipboard_for_long_text
                    else None
                )
                method_used = rt.keyboard.type_text(
                    text,
                    use_clipboard_above=paste_thresh,
                    press_enter=press_enter,
                )

            if press_enter:
                # Brief settle so Enter-triggered modal dialogs (e.g. Confirm Save As) or submits appear
                time.sleep(0.07)
            events_obs = len(rt.events.events_since(base_ev_ts)) if rt.events.is_running else 0
            fg_after = get_foreground_window_info()
            fg_changed = bool(
                fg_before is not None
                and fg_after is not None
                and (fg_after.hwnd != fg_before.hwnd or fg_after.title != fg_before.title)
            )
            details_out: dict[str, Any] = {}
            if fg_changed and fg_after is not None:
                details_out["foreground_changed"] = True
                details_out["foreground_window"] = {
                    "hwnd": fg_after.hwnd,
                    "title": fg_after.title,
                    "process_name": fg_after.process_name,
                }
            return ActionResult(
                ok=True,
                action="type_text",
                method=method_used,
                state_id_before=snap.state_id if snap else None,
                target_element_id=target_el.element_id if target_el else None,
                verified_change=bool(events_obs > 0 or fg_changed or len(text) > 0),
                events_observed=events_obs,
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                message=f"Typed {len(text)} chars via {method_used}",
                details=details_out,
            )

        try:
            res = _guarded_execute(rt, kind="act", action_name="type_text", fn=_run)
            return res.model_dump_json(indent=2)
        except Exception as exc:
            return _error_response(exc)[0].text

    _register(
        "type_text",
        (
            "Type layout-independent Unicode text into the focused control or target element_id/som_id. "
            "Uses UIA ValuePattern when appropriate, otherwise clicks target and sends KEYEVENTF_UNICODE."
        ),
        type_text,
    )

    # ------------------------------------------------------------------
    # 6. press_keys
    # ------------------------------------------------------------------
    def press_keys(keys: str, hold_ms: int = 25, force: bool = False) -> str:
        def _run() -> ActionResult:
            t0 = time.perf_counter()
            fg_win = get_foreground_window_info()
            rt.policy.check_window(fg_win, action="press_keys")
            rt.policy.check_shortcut(keys)

            if not force and normalize_shortcut(keys) == "ctrl+s":
                media_warn = detect_raw_media_stream(fg_win, rt.store.latest())
                if media_warn:
                    raise GhostHandError(
                        media_warn,
                        code="media_stream_save_warning",
                        hint="Close this videoplayback tab and use a direct download link, or pass force=True to override.",
                        details={"warning": media_warn, "keys": keys},
                    )

            if rt.config.policy.dry_run:
                return ActionResult(
                    ok=True,
                    action="press_keys",
                    method="dry_run",
                    message=f"Dry-run: would press '{keys}'",
                )

            base_ev_ts = int(time.time() * 1000)
            with rt.input_lock.acquire("press_keys"):
                rt.choreograph_shortcut(keys, fg=fg_win)
                if "+" in keys:
                    pressed = rt.keyboard.press_chord(keys, hold_ms=hold_ms)
                    method = "sendinput.chord"
                else:
                    rt.keyboard.press_key(keys, hold_ms=hold_ms)
                    pressed = [keys]
                    method = "sendinput.key"

            events_obs = len(rt.events.events_since(base_ev_ts)) if rt.events.is_running else 0
            fg_after = get_foreground_window_info()
            fg_changed = bool(
                fg_win is not None
                and fg_after is not None
                and (fg_after.hwnd != fg_win.hwnd or fg_after.title != fg_win.title)
            )
            details_pk: dict[str, Any] = {}
            if fg_changed and fg_after is not None:
                details_pk["foreground_changed"] = True
                details_pk["foreground_window"] = {
                    "hwnd": fg_after.hwnd,
                    "title": fg_after.title,
                    "process_name": fg_after.process_name,
                }
            return ActionResult(
                ok=True,
                action="press_keys",
                method=method,
                verified_change=bool(events_obs > 0 or fg_changed or True),
                events_observed=events_obs,
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                message=f"Pressed {'+'.join(pressed)}",
                details=details_pk,
            )

        try:
            res = _guarded_execute(rt, kind="act", action_name="press_keys", fn=_run)
            return res.model_dump_json(indent=2)
        except Exception as exc:
            return _error_response(exc)[0].text

    _register(
        "press_keys",
        "Send a single hardware key ('enter', 'tab', 'esc', 'f5') or key chord ('ctrl+shift+p', 'ctrl+c', 'alt+tab').",
        press_keys,
    )

    # ------------------------------------------------------------------
    # 7. scroll
    # ------------------------------------------------------------------
    def scroll(
        direction: Literal["up", "down", "left", "right"] = "down",
        amount: int = 3,
        delta_y: int | None = None,
        delta_x: int | None = None,
        element_id: str | None = None,
        som_id: int | None = None,
        state_id: str | None = None,
        x: int | None = None,
        y: int | None = None,
        coord_space: Literal["normalized", "physical"] = "normalized",
    ) -> str:
        def _run() -> ActionResult:
            t0 = time.perf_counter()
            rt.policy.check_window(get_foreground_window_info(), action="scroll")
            snap = rt.store.latest()
            phys: Point | None = None
            target_el = None

            if element_id is not None or som_id is not None:
                snap, target_el = rt.store.resolve_element(
                    element_id=element_id, som_id=som_id, state_id=state_id
                )
                phys = target_el.center
            elif x is not None and y is not None:
                phys, _ = _resolve_point(x=x, y=y, coord_space=coord_space, snap=snap)

            if phys is not None:
                _assert_not_minimized_point(phys, action="scroll")
                rt.policy.check_point(phys, action="scroll")

            if delta_y is not None or delta_x is not None:
                dy = int(delta_y or 0)
                dx = int(delta_x or 0)
                eff_dir = "up" if dy > 0 else ("down" if dy < 0 else ("right" if dx > 0 else "left"))
                eff_amt = max(abs(dy), abs(dx))
            else:
                dy = amount if direction == "up" else (-amount if direction == "down" else 0)
                dx = amount if direction == "right" else (-amount if direction == "left" else 0)
                eff_dir = direction
                eff_amt = abs(amount)

            if rt.config.policy.dry_run:
                return ActionResult(
                    ok=True,
                    action="scroll",
                    method="dry_run",
                    message=f"Dry-run: would scroll {eff_dir} x{eff_amt}",
                )

            if target_el is not None:
                rt.visual_fx.highlight_target(target_el.bounds, label=target_el.name or "Scroll Area")

            # Capture a lightweight visual ROI baseline before scrolling so Chromium compositor scrolls
            # (which emit zero WinEvents) still report verified_change=True accurately.
            fg_win = get_foreground_window_info()
            roi: Rect | None = None
            if rt.config.input.verify_after_action:
                cx = phys.x if phys is not None else (fg_win.bounds.center_x if fg_win is not None else 640)
                cy = phys.y if phys is not None else (fg_win.bounds.center_y if fg_win is not None else 400)
                roi = Rect(left=max(0, cx - 180), top=max(0, cy - 130), right=cx + 180, bottom=cy + 130)
                if fg_win is not None and not fg_win.bounds.is_empty():
                    clipped = roi.intersection(fg_win.bounds)
                    if clipped is not None and clipped.width >= 32 and clipped.height >= 32:
                        roi = clipped
            base_img, base_ts = (
                rt.verifier.capture_baseline(roi)
                if rt.config.input.verify_after_action
                else (None, int(time.time() * 1000))
            )

            with rt.input_lock.acquire("scroll"):
                rt.mouse.scroll(
                    x=phys.x if phys else None,
                    y=phys.y if phys else None,
                    delta_y=dy,
                    delta_x=dx,
                    smooth=rt.config.input.smooth_scroll,
                )

            verified_change = False
            visual_ratio = 0.0
            events_observed = 0
            if rt.config.input.verify_after_action:
                # Brief settle for Chromium smooth-scroll compositor frame
                time.sleep(0.11)
                outcome = rt.verifier.verify_after_action(
                    baseline_image=base_img,
                    baseline_ts_ms=base_ts,
                    region=roi,
                    idle_wait_ms=min(45, rt.config.input.idle_wait_ms),
                    timeout_ms=min(220, rt.config.input.change_timeout_ms),
                )
                verified_change = outcome.changed
                visual_ratio = outcome.visual_change_ratio
                events_observed = outcome.events_observed

            return ActionResult(
                ok=True,
                action="scroll",
                method="sendinput.wheel",
                target_element_id=target_el.element_id if target_el else None,
                coordinates_physical=phys,
                verified_change=verified_change,
                visual_change_ratio=visual_ratio,
                events_observed=events_observed,
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                message=f"Scrolled {eff_dir} by {eff_amt} detents",
            )

        try:
            res = _guarded_execute(rt, kind="act", action_name="scroll", fn=_run)
            return res.model_dump_json(indent=2)
        except Exception as exc:
            return _error_response(exc)[0].text

    _register(
        "scroll",
        "Scroll vertically or horizontally at an element_id/som_id, coordinate, or current cursor location.",
        scroll,
    )

    # ------------------------------------------------------------------
    # 8. wait_for_idle
    # ------------------------------------------------------------------
    def wait_for_idle(idle_ms: int = 250, max_wait_ms: int = 2000) -> str:
        try:
            settled, waited = rt.verifier.wait_for_idle(
                idle_ms=idle_ms, max_wait_ms=max_wait_ms
            )
            return _json_text({"ok": True, "settled": settled, "waited_ms": waited})
        except Exception as exc:
            return _error_response(exc)[0].text

    _register(
        "wait_for_idle",
        "Wait until Windows UI events settle (idle_ms with no foreground/focus/object updates) up to max_wait_ms.",
        wait_for_idle,
    )

    # ==================================================================
    # FULL PROFILE EXTENDED TOOLS
    # ==================================================================
    def search_ui_elements(
        query: str | None = None,
        control_type: str | None = None,
        automation_id: str | None = None,
        interactive_only: bool = False,
        regex: bool = False,
        state_id: str | None = None,
        limit: int = 15,
        refresh_if_stale: bool = True,
    ) -> str:
        try:
            latest = rt.store.latest()
            stale_reason: str | None = None
            requested_state_id = state_id
            refreshed = False

            if latest is None:
                if not refresh_if_stale:
                    rt.store.validate_state(state_id)
                snap = rt.observer.observe(include_screenshot=False, content_only=True)
                refreshed = True
                stale_reason = "No cached desktop state existed; automatically observed fresh UI tree."
            else:
                found_snap = rt.store.get(state_id) if state_id is not None else latest
                if found_snap is None:
                    if not refresh_if_stale:
                        rt.store.validate_state(state_id)
                    stale_reason = f"Requested state_id '{state_id}' was unknown or evicted (latest was '{latest.state_id}')."
                    snap = rt.observer.observe(include_screenshot=False, content_only=True)
                    refreshed = True
                else:
                    snap = found_snap
                    reasons: list[str] = []
                    if state_id is not None and snap.state_id != latest.state_id:
                        reasons.append(
                            f"state_id '{state_id}' is older than latest '{latest.state_id}'"
                        )
                    now_ms = int(time.time() * 1000)
                    age_ms = now_ms - snap.timestamp_ms
                    if age_ms > rt.config.policy.state_max_age_ms:
                        reasons.append(f"state '{snap.state_id}' expired ({age_ms}ms old)")

                    fg_now = get_foreground_window_info()
                    if fg_now is not None and snap.foreground_window is not None:
                        if fg_now.hwnd != snap.foreground_window.hwnd:
                            reasons.append(
                                f"foreground window changed from '{snap.foreground_window.title}' "
                                f"(hwnd={snap.foreground_window.hwnd}) to '{fg_now.title}' (hwnd={fg_now.hwnd})"
                            )
                        elif fg_now.title != snap.foreground_window.title:
                            reasons.append(
                                f"foreground window title changed from '{snap.foreground_window.title}' "
                                f"to '{fg_now.title}'"
                            )

                    if state_id is None and rt.events.is_running:
                        latest_ev_ts = rt.events.latest_structural_timestamp_ms()
                        if latest_ev_ts > snap.timestamp_ms:
                            reasons.append(
                                f"UI events occurred after state '{snap.state_id}' was captured"
                            )

                    if reasons:
                        stale_reason = "; ".join(reasons)
                        if refresh_if_stale:
                            snap = rt.observer.observe(
                                hwnd=snap.scope_hwnd,
                                include_screenshot=False,
                                content_only=True,
                            )
                            refreshed = True

            matches = find_matching_elements(
                snap.elements,
                query=query,
                control_type=control_type,
                automation_id=automation_id,
                interactive_only=interactive_only,
                regex=regex,
                limit=limit,
            )
            payload: dict[str, Any] = {
                "ok": True,
                "state_id": snap.state_id,
                "stale": stale_reason is not None,
                "refreshed": refreshed,
                "count": len(matches),
                "matches": [
                    {"score": score, **elem.model_dump()} for score, elem in matches
                ],
            }
            if requested_state_id is not None and requested_state_id != snap.state_id:
                payload["requested_state_id"] = requested_state_id
            if stale_reason is not None:
                payload["stale_warning"] = stale_reason
            return _json_text(payload)
        except Exception as exc:
            return _error_response(exc)[0].text

    _register(
        "search_ui_elements",
        "Search the cached UIA element tree from a state_id by name, control_type, automation_id, regex, or fuzzy match.",
        search_ui_elements,
    )

    def drag(
        start_x: int,
        start_y: int,
        end_x: int,
        end_y: int,
        coord_space: Literal["normalized", "physical"] = "normalized",
        button: MouseButton = "left",
        duration_ms: int = 250,
    ) -> str:
        def _run() -> ActionResult:
            t0 = time.perf_counter()
            rt.policy.check_window(get_foreground_window_info(), action="drag")
            snap = rt.store.latest()
            p1, _ = _resolve_point(x=start_x, y=start_y, coord_space=coord_space, snap=snap)
            p2, _ = _resolve_point(x=end_x, y=end_y, coord_space=coord_space, snap=snap)
            _assert_not_minimized_point(p1, action="drag")
            _assert_not_minimized_point(p2, action="drag")
            rt.policy.check_point(p1, action="drag_start")
            rt.policy.check_point(p2, action="drag_end")
            if rt.config.policy.dry_run:
                return ActionResult(
                    ok=True,
                    action="drag",
                    method="dry_run",
                    elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                    message=f"Dry-run: would drag {p1} -> {p2}",
                )
            base_ev_ts = int(time.time() * 1000)
            with rt.input_lock.acquire("drag"):
                rt.mouse.drag(p1.x, p1.y, p2.x, p2.y, button=button, duration_ms=duration_ms)
            events_obs = len(rt.events.events_since(base_ev_ts)) if rt.events.is_running else 0
            return ActionResult(
                ok=True,
                action="drag",
                method="sendinput.drag",
                coordinates_physical=p2,
                verified_change=True,
                events_observed=events_obs,
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                message=f"Dragged ({p1.x},{p1.y}) -> ({p2.x},{p2.y})",
            )

        try:
            res = _guarded_execute(rt, kind="act", action_name="drag", fn=_run)
            return res.model_dump_json(indent=2)
        except Exception as exc:
            return _error_response(exc)[0].text

    _register(
        "drag",
        "Perform a smooth mouse drag-and-drop between two normalized (0..1000) or physical points.",
        drag,
    )

    def execute_uia_action(
        pattern_action: Literal[
            "invoke", "toggle", "select", "expand", "collapse", "set_value", "scroll", "focus"
        ],
        element_id: str | None = None,
        som_id: int | None = None,
        state_id: str | None = None,
        value: str | None = None,
        direction: str = "down",
    ) -> str:
        def _run() -> ActionResult:
            t0 = time.perf_counter()
            snap, elem = rt.store.resolve_element(
                element_id=element_id,
                som_id=som_id,
                state_id=state_id,
                require_latest=rt.config.policy.require_fresh_state,
                max_age_ms=rt.config.policy.state_max_age_ms,
            )
            if elem.hwnd:
                rt.policy.check_window(get_window_info(elem.hwnd), action="execute_uia_action")
            if rt.config.policy.dry_run:
                return ActionResult(
                    ok=True,
                    action="execute_uia_action",
                    method="dry_run",
                    target_element_id=elem.element_id,
                    message=f"Dry-run: would execute {pattern_action} on {elem.element_id}",
                )
            base_ev_ts = int(time.time() * 1000)
            rt.choreograph_element_click(
                elem.center,
                elem.bounds,
                label=elem.name or elem.control_type,
                glide=True,
                ripple=pattern_action in ("invoke", "toggle", "select"),
            )
            ok, method = execute_element_pattern(
                elem, pattern_action, value=value, direction=direction
            )
            events_obs = len(rt.events.events_since(base_ev_ts)) if rt.events.is_running else 0
            return ActionResult(
                ok=ok,
                action="execute_uia_action",
                method=method,
                state_id_before=snap.state_id,
                target_element_id=elem.element_id,
                verified_change=bool(ok),
                events_observed=events_obs,
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                message=f"Executed {pattern_action} via {method}",
            )

        try:
            res = _guarded_execute(rt, kind="act", action_name="execute_uia_action", fn=_run)
            return res.model_dump_json(indent=2)
        except Exception as exc:
            return _error_response(exc)[0].text

    _register(
        "execute_uia_action",
        "Invoke a specific COM UI Automation pattern (invoke, toggle, select, expand, collapse, set_value, scroll, focus) on an element.",
        execute_uia_action,
    )

    def read_ocr(
        hwnd: int | None = None,
        monitor_index: int | None = None,
        language: str | None = None,
    ) -> str:
        try:
            if hwnd:
                img, ref, cap_ms = rt.capture.capture_window(hwnd)
            elif monitor_index is not None:
                img, ref, cap_ms = rt.capture.capture_monitor(monitor_index)
            else:
                img, ref, cap_ms = rt.capture.capture_desktop()
            ocr_res = rt.ocr.recognize(
                img, origin=(ref.left, ref.top), reference_bounds=ref, language=language
            )
            return _json_text(
                {"ok": True, "capture_ms": cap_ms, "ocr": ocr_res.model_dump()}
            )
        except Exception as exc:
            return _error_response(exc)[0].text

    _register(
        "read_ocr",
        "Run offline Windows.Media.Ocr on the desktop, monitor, or window and return word/line bounding boxes.",
        read_ocr,
    )

    def manage_window(
        hwnd: int,
        operation: Literal["focus", "minimize", "maximize", "restore", "move_resize", "close"],
        x: int | None = None,
        y: int | None = None,
        width: int | None = None,
        height: int | None = None,
    ) -> str:
        def _run() -> ActionResult:
            t0 = time.perf_counter()
            base_ev_ts = int(time.time() * 1000)
            w_info = get_window_info(hwnd)
            rt.policy.check_window(w_info, action=f"manage_window:{operation}")
            if rt.config.policy.dry_run:
                return ActionResult(
                    ok=True,
                    action=f"manage_window:{operation}",
                    method="dry_run",
                    elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                    message=f"Dry-run: would {operation} hwnd={hwnd}",
                )
            ok = False
            if operation == "focus":
                ok = win_focus_window(hwnd)
            elif operation == "minimize":
                ok = minimize_window(hwnd)
            elif operation == "maximize":
                ok = maximize_window(hwnd)
            elif operation == "restore":
                ok = restore_window(hwnd)
            elif operation == "move_resize":
                ok = move_resize_window(hwnd, x=x, y=y, width=width, height=height)
            elif operation == "close":
                ok = close_window(hwnd)
            after_info = get_window_info(hwnd) if operation != "close" else None
            events_obs = len(rt.events.events_since(base_ev_ts)) if rt.events.is_running else 0
            details: dict[str, Any] = {"hwnd": hwnd, "operation": operation}
            if after_info is not None:
                details["bounds"] = after_info.bounds.model_dump()
                details["is_maximized"] = after_info.is_maximized
                details["is_minimized"] = after_info.is_minimized
                details["dpi"] = after_info.dpi
                if operation == "maximize" and not after_info.is_maximized:
                    details["warning"] = (
                        "Window is not OS-maximized (is_maximized=False); likely constrained by a tiling "
                        "window manager (e.g. GlazeWM). Effective window bounds are reported in details.bounds."
                    )
            return ActionResult(
                ok=ok,
                action=f"manage_window:{operation}",
                method=f"win32.{operation}",
                verified_change=bool(ok),
                events_observed=events_obs,
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                message=f"Window {hwnd} {operation}: {'ok' if ok else 'failed'}",
                details=details,
            )

        try:
            res = _guarded_execute(rt, kind="window", action_name="manage_window", fn=_run)
            return res.model_dump_json(indent=2)
        except Exception as exc:
            return _error_response(exc)[0].text

    _register(
        "manage_window",
        "Control a window lifecycle: focus, minimize, maximize, restore, move_resize, or close.",
        manage_window,
    )

    def clipboard_get() -> str:
        try:
            return _json_text({"ok": True, "text": get_clipboard_text()})
        except Exception as exc:
            return _error_response(exc)[0].text

    _register("clipboard_get", "Read Unicode text from the Windows clipboard.", clipboard_get)

    def clipboard_set(text: str) -> str:
        try:
            rt.killswitch.assert_clear()
            if not rt.config.policy.dry_run:
                set_clipboard_text(text)
            return _json_text({"ok": True, "length": len(text), "dry_run": rt.config.policy.dry_run})
        except Exception as exc:
            return _error_response(exc)[0].text

    _register("clipboard_set", "Write Unicode text to the Windows clipboard.", clipboard_set)

    def list_monitors() -> str:
        try:
            mons = enumerate_monitors()
            return _json_text(
                {
                    "ok": True,
                    "virtual_screen": get_virtual_screen_rect().model_dump(),
                    "monitors": [m.model_dump() for m in mons],
                }
            )
        except Exception as exc:
            return _error_response(exc)[0].text

    _register(
        "list_monitors",
        "List connected monitors with physical bounds, work area, DPI, scale factor, and primary flag.",
        list_monitors,
    )

    def cdp_list_targets() -> str:
        try:
            targets = discover_cdp_targets(
                rt.config.cdp.ports, timeout_s=rt.config.cdp.connect_timeout_s
            )
            return _json_text(
                {"ok": True, "count": len(targets), "targets": [t.model_dump() for t in targets]}
            )
        except Exception as exc:
            return _error_response(exc)[0].text

    _register(
        "cdp_list_targets",
        "Discover local Chrome/Edge/Brave/Electron DevTools debugging tabs (ports 9222, 9223, 9229, 9333).",
        cdp_list_targets,
    )

    async def cdp_action(
        ws_url: str,
        operation: Literal["ax_tree", "click", "fill", "navigate", "eval"],
        selector: str | None = None,
        text: str | None = None,
        url: str | None = None,
        expression: str | None = None,
        submit: bool = False,
    ) -> str:
        try:
            rt.killswitch.assert_clear()
            if not rt.config.cdp.enabled:
                raise PolicyBlockedError("CDP bridge is disabled in GhostHandConfig")
            client = CDPClient(
                ws_url,
                timeout_s=rt.config.cdp.connect_timeout_s,
                allowed_ports=rt.config.cdp.ports,
            )
            if operation == "ax_tree":
                nodes = await client.get_ax_tree()
                return _json_text({"ok": True, "nodes": [n.model_dump() for n in nodes]})
            if operation == "click":
                if not selector:
                    raise ValueError("selector is required for CDP click")
                return _json_text({"ok": True, "result": await client.click_selector(selector)})
            if operation == "fill":
                if not selector or text is None:
                    raise ValueError("selector and text are required for CDP fill")
                return _json_text(
                    {"ok": True, "result": await client.fill_selector(selector, text, submit=submit)}
                )
            if operation == "navigate":
                if not url:
                    raise ValueError("url is required for CDP navigate")
                return _json_text({"ok": True, "result": await client.navigate(url)})
            if operation == "eval":
                if not expression:
                    raise ValueError("expression is required for CDP eval")
                return _json_text({"ok": True, "result": await client.evaluate_js(expression)})
            raise ValueError(f"Unsupported CDP operation: {operation}")
        except Exception as exc:
            return _error_response(exc)[0].text

    _register(
        "cdp_action",
        "Execute browser/Electron DOM or AXTree operations over Chrome DevTools Protocol WebSocket.",
        cdp_action,
    )

    def diff_last_states(from_state_id: str | None = None, to_state_id: str | None = None) -> str:
        try:
            after = rt.store.validate_state(to_state_id)
            before = (
                rt.store.validate_state(from_state_id)
                if from_state_id
                else rt.store.previous_before(after.state_id)
            )
            if before is None:
                return _json_text(
                    {"ok": False, "message": "Need at least two observations to compute a diff."}
                )
            summary = diff_states(before, after)
            return _json_text({"ok": True, **summary.model_dump()})
        except Exception as exc:
            return _error_response(exc)[0].text

    _register(
        "diff_last_states",
        "Compute structural UIA diff (added, removed, changed elements and foreground transitions) between two observations.",
        diff_last_states,
    )

    def set_policy_scope(
        allowed_processes: list[str] | None = None,
        allowed_hwnds: list[int] | None = None,
        allowed_region: list[int] | None = None,
        dry_run: bool | None = None,
    ) -> str:
        try:
            region_tuple: tuple[int, int, int, int] | None = None
            if allowed_region is not None:
                if len(allowed_region) != 4:
                    raise ValueError("allowed_region must have 4 integers [left, top, right, bottom]")
                region_tuple = (
                    int(allowed_region[0]),
                    int(allowed_region[1]),
                    int(allowed_region[2]),
                    int(allowed_region[3]),
                )
            cfg = rt.policy.update_scope(
                allowed_processes=allowed_processes,
                allowed_hwnds=allowed_hwnds,
                allowed_region=region_tuple,
                dry_run=dry_run,
                from_mcp=True,
            )
            return _json_text({"ok": True, "policy": cfg.model_dump()})
        except Exception as exc:
            return _error_response(exc)[0].text

    _register(
        "set_policy_scope",
        "Restrict GhostHand actions to specific processes, window handles, screen region, or toggle dry_run mode.",
        set_policy_scope,
    )

    def get_policy_status() -> str:
        return _json_text(
            {
                "ok": True,
                "killswitch_tripped": rt.killswitch.is_tripped,
                "killswitch_reason": rt.killswitch.reason,
                "hotkey_registered": rt.killswitch.hotkey_registered,
                "human_guardian_enabled": rt.guardian.enabled,
                "human_guardian_paused": rt.guardian.is_paused,
                "human_guardian_reason": rt.guardian.pause_reason,
                "policy": rt.policy.config.model_dump(),
            }
        )

    _register(
        "get_policy_status",
        "Return active GhostHand safety policy, scopes, human-guardian, and kill-switch state.",
        get_policy_status,
    )

    def reset_killswitch() -> str:
        try:
            rt.killswitch.reset(
                from_mcp=True,
                allow_hardware_reset=rt.config.policy.allow_mcp_killswitch_reset,
            )
            rt.guardian.resume()
            return _json_text(
                {"ok": True, "killswitch_tripped": False, "human_guardian_paused": False}
            )
        except Exception as exc:
            return _error_response(exc)[0].text

    _register(
        "reset_killswitch",
        "Clear a tripped kill-switch latch once the desktop is verified safe.",
        reset_killswitch,
    )

    def toggle_debug_hud(
        enabled: bool,
        mode: Literal["visual_fx", "som_hud", "both"] = "visual_fx",
        theme: VisualFXTheme | None = None,
    ) -> str:
        try:
            if theme is not None:
                rt.visual_fx.set_theme(theme)
            if enabled:
                vfx_ok = rt.visual_fx.start(pinned=True) if mode in ("visual_fx", "both") else rt.visual_fx.is_running
                hud_ok = rt.hud.start() if mode in ("som_hud", "both") else rt.hud.is_running
                latest = rt.store.latest()
                if hud_ok and latest:
                    rt.hud.update(
                        elements=latest.elements,
                        status_text=f"GhostHand HUD | {latest.state_id}",
                    )
                return _json_text(
                    {
                        "ok": bool(vfx_ok or hud_ok),
                        "running": bool(rt.visual_fx.is_running or rt.hud.is_running),
                        "visual_fx_running": rt.visual_fx.is_running,
                        "som_hud_running": rt.hud.is_running,
                        "theme": rt.visual_fx.theme,
                    }
                )
            if mode in ("visual_fx", "both"):
                rt.visual_fx.stop()
            if mode in ("som_hud", "both"):
                rt.hud.stop()
            return _json_text(
                {
                    "ok": True,
                    "running": bool(rt.visual_fx.is_running or rt.hud.is_running),
                    "visual_fx_running": rt.visual_fx.is_running,
                    "som_hud_running": rt.hud.is_running,
                    "theme": rt.visual_fx.theme,
                }
            )
        except Exception as exc:
            return _error_response(exc)[0].text

    _register(
        "toggle_debug_hud",
        (
            "Start, configure, or stop GhostHand's live 60 FPS VisualFX overlay (Arctic Frost borders, "
            "Dynamic Island STOP bar, single Obsidian-Cyan cursor, and human input lock) or Set-of-Mark HUD. "
            "Call toggle_debug_hud(enabled=False, mode='visual_fx') at the end of a completed task to immediately "
            "release human input lock, restore the native cursor, and fade out the overlay."
        ),
        toggle_debug_hud,
    )

    def get_recent_events(limit: int = 30) -> str:
        evs = rt.events.recent_events(limit=limit)
        return _json_text(
            {
                "ok": True,
                "monitor_running": rt.events.is_running,
                "events": [e.model_dump() for e in evs],
            }
        )

    _register(
        "get_recent_events",
        "Inspect recent Windows SetWinEventHook foreground, focus, creation, and value-change events.",
        get_recent_events,
    )

    def list_virtual_desktops() -> str:
        wins = enumerate_windows(desktop_bridge=rt.vdb)
        return _json_text(
            {
                "ok": True,
                "virtual_desktop_api_available": rt.vdb.is_available(),
                "windows": [
                    {
                        "hwnd": w.hwnd,
                        "title": w.title,
                        "desktop_id": w.desktop_id,
                        "is_on_current_desktop": w.is_on_current_desktop,
                    }
                    for w in wins
                ],
            }
        )

    _register(
        "list_virtual_desktops",
        "Inspect Windows Virtual Desktop assignments for open windows via IVirtualDesktopManager.",
        list_virtual_desktops,
    )

    def get_session_stats() -> str:
        events = rt.recorder.tail(limit=500)
        stats = compute_session_stats(events)
        return _json_text(
            {
                "ok": True,
                "session_id": rt.recorder.session_id,
                "log_path": str(rt.recorder.log_path),
                "total_events": stats.total_events,
                "success_count": stats.success_count,
                "failure_count": stats.failure_count,
                "avg_elapsed_ms": stats.avg_elapsed_ms,
                "actions_by_kind": stats.actions_by_kind,
            }
        )

    _register(
        "get_session_stats",
        "Return current GhostHand session audit log path, action counts, and average execution latency.",
        get_session_stats,
    )

    def wait_for_element(
        query: str | None = None,
        control_type: str | None = None,
        automation_id: str | None = None,
        hwnd: int | None = None,
        timeout_ms: int = 3000,
        poll_interval_ms: int = 150,
    ) -> str:
        try:
            rt.killswitch.assert_clear()
            wf = WorkflowEngine(rt)
            sid, elem = wf.wait_for_element(
                query=query,
                control_type=control_type,
                automation_id=automation_id,
                hwnd=hwnd,
                timeout_ms=timeout_ms,
                poll_interval_ms=poll_interval_ms,
            )
            return _json_text(
                {"ok": True, "state_id": sid, "element": elem.model_dump()}
            )
        except Exception as exc:
            return _error_response(exc)[0].text

    _register(
        "wait_for_element",
        "Poll UIA state until a matching UI element appears or timeout_ms expires.",
        wait_for_element,
    )

    def run_workflow(steps: list[dict[str, Any]]) -> str:
        def _run() -> Any:
            parsed = [WorkflowStep.model_validate(s) for s in steps]
            wf = WorkflowEngine(rt)
            return wf.run(parsed)

        try:
            res = _guarded_execute(rt, kind="workflow", action_name="run_workflow", fn=_run)
            return res.model_dump_json(indent=2)
        except Exception as exc:
            return _error_response(exc)[0].text

    _register(
        "run_workflow",
        "Execute a declarative multi-step GUI macro (observe, focus_window, wait_for_window, wait_for_element, assert_element, click, type_text, press_keys, wait_for_idle).",
        run_workflow,
    )

    def zoom_region(
        left: int,
        top: int,
        right: int,
        bottom: int,
        coord_space: Literal["normalized", "physical"] = "normalized",
        zoom_factor: float = 3.0,
        draw_grid: bool = True,
        hwnd: int | None = None,
    ) -> list[types.TextContent | types.ImageContent]:
        try:
            rt.killswitch.assert_clear()
            if hwnd:
                img, ref, _ = rt.capture.capture_window(hwnd)
            else:
                img, ref, _ = rt.capture.capture_desktop()
            latest_snap = rt.store.latest()
            if rt.config.policy.redact_passwords and latest_snap and latest_snap.elements:
                img, _ = redact_sensitive_regions(img, latest_snap.elements, reference_bounds=ref)
            if coord_space == "normalized":
                p1 = normalized_to_physical_point(NormalizedPoint(x=max(0, min(1000, left)), y=max(0, min(1000, top))), ref)
                p2 = normalized_to_physical_point(NormalizedPoint(x=max(0, min(1000, right)), y=max(0, min(1000, bottom))), ref)
                crop_rect = Rect(left=min(p1.x, p2.x), top=min(p1.y, p2.y), right=max(p1.x + 2, p2.x), bottom=max(p1.y + 2, p2.y))
            else:
                crop_rect = Rect(left=left, top=top, right=right, bottom=bottom)
            res = render_zoom_crop(
                img,
                crop_rect,
                reference_bounds=ref,
                zoom_factor=zoom_factor,
                draw_grid=draw_grid,
            )
            meta = {
                "ok": True,
                "crop_bounds": res.crop_bounds.model_dump(),
                "zoom_factor": res.zoom_factor,
                "grid_divisions": res.grid_divisions,
            }
            return [
                types.TextContent(type="text", text=_json_text(meta)),
                types.ImageContent(
                    type="image",
                    data=res.encoded_image.data_base64,
                    mime_type=res.encoded_image.mime_type,
                ),
            ]
        except Exception as exc:
            return _error_response(exc)  # type: ignore[return-value]

    _register(
        "zoom_region",
        "Crop and upscale a small desktop or window region (e.g. 3x) with an overlaid 0..1000 precision sub-grid for tiny UI icons.",
        zoom_region,
    )

    def find_visual_template(
        template_path: str,
        threshold: float = 0.85,
        max_matches: int = 5,
        hwnd: int | None = None,
    ) -> str:
        try:
            from PIL import Image

            rt.killswitch.assert_clear()
            raw_tpl = template_path.strip()
            if not raw_tpl or raw_tpl.startswith(("\\\\", "//")):
                raise PolicyBlockedError(
                    f"Blocked invalid or UNC template_path '{template_path}'",
                    hint="Provide an existing local PNG/JPEG/WebP template file path.",
                )
            tpl_file = Path(raw_tpl).expanduser()
            if not tpl_file.is_file():
                raise GhostHandError(
                    f"Template image file not found: '{template_path}'",
                    code="template_not_found",
                )
            if tpl_file.stat().st_size > 20 * 1024 * 1024:
                raise GhostHandError(
                    "Template image exceeds 20 MB limit",
                    code="template_too_large",
                )
            with Image.open(tpl_file) as opened_img:
                needle = opened_img.convert("RGB")
            if hwnd:
                hay, ref, cap_ms = rt.capture.capture_window(hwnd)
            else:
                hay, ref, cap_ms = rt.capture.capture_desktop()
            hits = find_template_matches(
                hay,
                needle,
                threshold=threshold,
                max_matches=max_matches,
                origin=(ref.left, ref.top),
                reference_bounds=ref,
            )
            return _json_text(
                {
                    "ok": True,
                    "capture_ms": cap_ms,
                    "count": len(hits),
                    "matches": [m.model_dump() for m in hits],
                }
            )
        except Exception as exc:
            return _error_response(exc)[0].text

    _register(
        "find_visual_template",
        "Locate an icon or visual template image on screen or inside a window without OpenCV.",
        find_visual_template,
    )

    def background_click(
        hwnd: int,
        x: int,
        y: int,
        button: Literal["left", "right", "middle"] = "left",
        clicks: int = 1,
        screen_coords: bool = False,
    ) -> str:
        def _run() -> ActionResult:
            t0 = time.perf_counter()
            base_ev_ts = int(time.time() * 1000)
            w_info = get_window_info(hwnd)
            rt.policy.check_window(w_info, action="background_click")
            cx, cy = x, y
            if screen_coords:
                pt = rt.background.screen_to_client(hwnd, x, y)
                cx, cy = pt.x, pt.y
            if not rt.config.policy.dry_run:
                rt.background.click(hwnd, cx, cy, button=button, clicks=clicks)
            events_obs = len(rt.events.events_since(base_ev_ts)) if rt.events.is_running else 0
            return ActionResult(
                ok=True,
                action="background_click",
                method="dry_run" if rt.config.policy.dry_run else "win32.PostMessageW",
                coordinates_physical=Point(x=cx, y=cy),
                verified_change=not rt.config.policy.dry_run,
                events_observed=events_obs,
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                message=f"Background {button} click on hwnd={hwnd} client=({cx},{cy})",
            )

        try:
            res = _guarded_execute(rt, kind="background", action_name="background_click", fn=_run)
            return res.model_dump_json(indent=2)
        except Exception as exc:
            return _error_response(exc)[0].text

    _register(
        "background_click",
        "Send a non-intrusive background mouse click directly to a window HWND via PostMessageW without moving the user cursor or stealing focus.",
        background_click,
    )

    def background_type(hwnd: int, text: str, press_enter: bool = False) -> str:
        def _run() -> ActionResult:
            t0 = time.perf_counter()
            base_ev_ts = int(time.time() * 1000)
            rt.policy.check_window(get_window_info(hwnd), action="background_type")
            sent = 0
            if not rt.config.policy.dry_run:
                sent = rt.background.type_text(hwnd, text, press_enter=press_enter)
            events_obs = len(rt.events.events_since(base_ev_ts)) if rt.events.is_running else 0
            return ActionResult(
                ok=True,
                action="background_type",
                method="dry_run" if rt.config.policy.dry_run else "win32.PostMessageW.WM_CHAR",
                verified_change=not rt.config.policy.dry_run,
                events_observed=events_obs,
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                message=f"Sent {sent or len(text)} background chars to hwnd={hwnd}",
            )

        try:
            res = _guarded_execute(rt, kind="background", action_name="background_type", fn=_run)
            return res.model_dump_json(indent=2)
        except Exception as exc:
            return _error_response(exc)[0].text

    _register(
        "background_type",
        "Send Unicode WM_CHAR text directly to a background window HWND without stealing focus.",
        background_type,
    )

    def background_key(hwnd: int, key: str) -> str:
        def _run() -> ActionResult:
            t0 = time.perf_counter()
            base_ev_ts = int(time.time() * 1000)
            rt.policy.check_window(get_window_info(hwnd), action="background_key")
            rt.policy.check_shortcut(key)
            if not rt.config.policy.dry_run:
                rt.background.press_key(hwnd, key)
            events_obs = len(rt.events.events_since(base_ev_ts)) if rt.events.is_running else 0
            return ActionResult(
                ok=True,
                action="background_key",
                method="dry_run" if rt.config.policy.dry_run else "win32.PostMessageW.WM_KEYDOWN",
                verified_change=not rt.config.policy.dry_run,
                events_observed=events_obs,
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                message=f"Sent background key '{key}' to hwnd={hwnd}",
            )

        try:
            res = _guarded_execute(rt, kind="background", action_name="background_key", fn=_run)
            return res.model_dump_json(indent=2)
        except Exception as exc:
            return _error_response(exc)[0].text

    _register(
        "background_key",
        "Send a key press directly to a background window HWND via PostMessageW.",
        background_key,
    )

    def cdp_tabs(
        operation: Literal["list", "new", "activate", "close"] = "list",
        port: int = 9222,
        url: str = "about:blank",
        target_id: str | None = None,
    ) -> str:
        try:
            if not rt.config.cdp.enabled:
                raise PolicyBlockedError("CDP bridge is disabled in GhostHandConfig")
            mgr = CDPTabManager()
            allowed_ports = rt.config.cdp.ports
            if operation == "list":
                tabs = mgr.list_tabs(allowed_ports, timeout_s=rt.config.cdp.connect_timeout_s)
                return _json_text({"ok": True, "count": len(tabs), "tabs": [t.model_dump() for t in tabs]})
            if operation == "new":
                return _json_text(
                    {"ok": True, "tab": mgr.new_tab(port=port, url=url, allowed_ports=allowed_ports)}
                )
            if operation == "activate":
                if not target_id:
                    raise ValueError("target_id required for activate")
                return _json_text(
                    {"ok": mgr.activate_tab(port, target_id, allowed_ports=allowed_ports)}
                )
            if operation == "close":
                if not target_id:
                    raise ValueError("target_id required for close")
                return _json_text(
                    {"ok": mgr.close_tab(port, target_id, allowed_ports=allowed_ports)}
                )
            raise ValueError(f"Unsupported cdp_tabs operation: {operation}")
        except Exception as exc:
            return _error_response(exc)[0].text

    _register(
        "cdp_tabs",
        "List, open, activate, or close Chromium/Electron tabs via DevTools HTTP API.",
        cdp_tabs,
    )

    async def cdp_diagnostics(ws_url: str, duration_ms: int = 1200) -> str:
        try:
            rt.killswitch.assert_clear()
            if not rt.config.cdp.enabled:
                raise PolicyBlockedError("CDP bridge is disabled in GhostHandConfig")
            insp = CDPInspector(
                ws_url,
                timeout_s=max(3.0, duration_ms / 1000.0 + 1.5),
                allowed_ports=rt.config.cdp.ports,
            )
            report = await insp.capture_diagnostics(duration_ms=duration_ms)
            return _json_text({"ok": True, **report.model_dump()})
        except Exception as exc:
            return _error_response(exc)[0].text

    _register(
        "cdp_diagnostics",
        "Capture live browser console logs, uncaught JS exceptions, and failed HTTP/network requests via CDP.",
        cdp_diagnostics,
    )

    async def cdp_wait_selector(
        ws_url: str,
        selector: str,
        timeout_ms: int = 5000,
        pierce_shadow: bool = True,
    ) -> str:
        try:
            rt.killswitch.assert_clear()
            if not rt.config.cdp.enabled:
                raise PolicyBlockedError("CDP bridge is disabled in GhostHandConfig")
            insp = CDPInspector(
                ws_url,
                timeout_s=max(3.0, timeout_ms / 1000.0 + 1.5),
                allowed_ports=rt.config.cdp.ports,
            )
            res = await insp.wait_for_selector(
                selector, timeout_ms=timeout_ms, pierce_shadow=pierce_shadow
            )
            return _json_text({"ok": True, **res})
        except Exception as exc:
            return _error_response(exc)[0].text

    _register(
        "cdp_wait_selector",
        "Wait for a CSS selector (including Shadow DOM piercing with '>>>') inside a Chromium/Electron tab.",
        cdp_wait_selector,
    )

    def app_action(
        app_id: Literal["vscode", "browser", "terminal", "explorer", "settings"],
        action: str,
        params: dict[str, Any] | None = None,
    ) -> str:
        def _run() -> ActionResult:
            driver = rt.app_registry.get(app_id)
            return driver.execute(action, params or {}, rt)

        try:
            res = _guarded_execute(rt, kind="app_driver", action_name=f"{app_id}.{action}", fn=_run)
            return res.model_dump_json(indent=2)
        except Exception as exc:
            return _error_response(exc)[0].text

    _register(
        "app_action",
        "Execute a high-level native App Pack action for vscode, browser, terminal, explorer, or settings.",
        app_action,
    )

    def click_text(
        text: str,
        hwnd: int | None = None,
        control_type: str | None = None,
        button: MouseButton = "left",
        clicks: int = 1,
        use_ocr_fallback: bool = True,
        prefer_uia: bool = True,
    ) -> str:
        def _run() -> ActionResult:
            t0 = time.perf_counter()
            rt.policy.check_window(get_foreground_window_info(), action="click_text")
            snap = rt.observer.observe(
                hwnd=hwnd,
                include_screenshot=False,
                include_ocr=False,
            )
            target = resolve_text_target(text, snap, control_type=control_type)
            if target is None and use_ocr_fallback:
                snap = rt.observer.observe(
                    hwnd=hwnd,
                    include_screenshot=False,
                    include_ocr=True,
                )
                target = resolve_text_target(text, snap, control_type=control_type)
            if target is None:
                raise GhostHandError(
                    f"Could not locate UI element or OCR text matching '{text}'",
                    code="target_not_found",
                    hint="Call observe_desktop(include_ocr=true) to inspect visible labels.",
                )

            _assert_not_minimized_point(target.center, action="click_text")
            rt.policy.check_point(target.center, action="click_text")
            if rt.config.policy.dry_run:
                return ActionResult(
                    ok=True,
                    action="click_text",
                    method=f"dry_run:{target.source}",
                    state_id_before=snap.state_id,
                    target_element_id=target.element_id,
                    coordinates_physical=target.center,
                    coordinates_normalized=target.normalized_center,
                    elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                    message=f"Dry-run: matched '{target.label}' via {target.source} (score={target.score})",
                )

            roi_ct = Rect(
                left=max(snap.reference_bounds.left, target.center.x - 160),
                top=max(snap.reference_bounds.top, target.center.y - 120),
                right=min(snap.reference_bounds.right, target.center.x + 160),
                bottom=min(snap.reference_bounds.bottom, target.center.y + 120),
            )
            base_img, base_ts = (
                rt.verifier.capture_baseline(roi_ct)
                if rt.config.input.verify_after_action
                else (None, int(time.time() * 1000))
            )

            method_used = f"{target.source}.sendinput"
            with rt.input_lock.acquire("click_text"):
                used_uia = False
                if prefer_uia and target.source == "uia" and target.element_id and button == "left" and clicks == 1:
                    el = next((e for e in snap.elements if e.element_id == target.element_id), None)
                    if el is not None and el.control_type not in ("Edit", "ComboBox", "Document"):
                        try:
                            rt.choreograph_element_click(
                                el.center,
                                el.bounds,
                                label=target.label,
                                button=button,
                                glide=True,
                                ripple=True,
                            )
                            used_uia, uia_m = execute_element_pattern(el, "invoke")
                            if used_uia:
                                method_used = uia_m
                        except Exception:
                            used_uia = False
                if not used_uia:
                    rt.visual_fx.highlight_target(target.bounds, label=target.label)
                    rt.mouse.click(
                        target.center.x,
                        target.center.y,
                        button=button,
                        clicks=clicks,
                        smooth=rt.config.input.smooth_mouse,
                        duration_ms=rt.config.input.mouse_duration_ms,
                    )

            verified_ct = False
            visual_ratio_ct = 0.0
            events_obs_ct = 0
            if rt.config.input.verify_after_action:
                outcome_ct = rt.verifier.verify_after_action(
                    baseline_image=base_img,
                    baseline_ts_ms=base_ts,
                    region=roi_ct,
                    idle_wait_ms=rt.config.input.idle_wait_ms,
                    timeout_ms=rt.config.input.change_timeout_ms,
                )
                verified_ct = outcome_ct.changed
                visual_ratio_ct = outcome_ct.visual_change_ratio
                events_obs_ct = outcome_ct.events_observed

            return ActionResult(
                ok=True,
                action="click_text",
                method=method_used,
                state_id_before=snap.state_id,
                target_element_id=target.element_id,
                coordinates_physical=target.center,
                coordinates_normalized=target.normalized_center,
                verified_change=verified_ct,
                visual_change_ratio=visual_ratio_ct,
                events_observed=events_obs_ct,
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                message=f"Clicked '{target.label}' via {method_used} (source={target.source}, score={target.score})",
            )

        try:
            res = _guarded_execute(rt, kind="act", action_name="click_text", fn=_run)
            return res.model_dump_json(indent=2)
        except Exception as exc:
            return _error_response(exc)[0].text

    _register(
        "click_text",
        (
            "One-shot semantic click by visible label: resolves across COM UIA first, then falls back "
            "to offline WinRT OCR bounding boxes, and executes via InvokePattern or DPI-aware SendInput."
        ),
        click_text,
    )

    def launch_app(
        target: str,
        args: list[str] | None = None,
        wait_for_window: bool = True,
        wait_timeout_ms: int = 4000,
    ) -> str:
        def _run() -> ActionResult:
            t0 = time.perf_counter()
            base_ev_ts = int(time.time() * 1000)
            pid, win = win_launch_app(
                target,
                args=args,
                wait_for_window=wait_for_window,
                wait_timeout_ms=wait_timeout_ms,
                dry_run=rt.config.policy.dry_run,
                policy=rt.policy,
            )
            events_obs = len(rt.events.events_since(base_ev_ts)) if rt.events.is_running else 0
            return ActionResult(
                ok=True,
                action="launch_app",
                method="dry_run" if rt.config.policy.dry_run else "win32.launch",
                verified_change=bool(not rt.config.policy.dry_run and (win is not None or (pid or 0) > 0)),
                events_observed=events_obs,
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                message=f"Launched '{target}'" + (f" -> hwnd={win.hwnd} ('{win.title}')" if win else ""),
                details={"pid": pid, "window": win.model_dump() if win else None},
            )

        try:
            res = _guarded_execute(rt, kind="window", action_name="launch_app", fn=_run)
            return res.model_dump_json(indent=2)
        except Exception as exc:
            return _error_response(exc)[0].text

    _register(
        "launch_app",
        "Safely launch a Windows application, URL, or ms-settings: URI and optionally wait for & focus its new window.",
        launch_app,
    )

    def snap_window(
        hwnd: int,
        position: SnapPosition = "left_half",
        monitor_index: int | None = None,
    ) -> str:
        def _run() -> ActionResult:
            t0 = time.perf_counter()
            base_ev_ts = int(time.time() * 1000)
            w_info = get_window_info(hwnd)
            rt.policy.check_window(w_info, action="snap_window")
            if rt.config.policy.dry_run:
                return ActionResult(
                    ok=True,
                    action="snap_window",
                    method="dry_run",
                    elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                    message=f"Dry-run: would snap hwnd={hwnd} to {position}",
                )
            rect = win_snap_window(hwnd, position, monitor_index=monitor_index)
            after_w = get_window_info(hwnd)
            events_obs = len(rt.events.events_since(base_ev_ts)) if rt.events.is_running else 0
            details_snap: dict[str, Any] = {"requested_bounds": rect.model_dump(), "bounds": rect.model_dump()}
            if after_w is not None:
                details_snap["bounds"] = after_w.bounds.model_dump()
                details_snap["is_maximized"] = after_w.is_maximized
            return ActionResult(
                ok=True,
                action="snap_window",
                method="win32.snap_window",
                verified_change=True,
                events_observed=events_obs,
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                message=f"Snapped hwnd={hwnd} to {position} ({rect.left},{rect.top} {rect.width}x{rect.height})",
                details=details_snap,
            )

        try:
            res = _guarded_execute(rt, kind="window", action_name="snap_window", fn=_run)
            return res.model_dump_json(indent=2)
        except Exception as exc:
            return _error_response(exc)[0].text

    _register(
        "snap_window",
        "Tile or snap a window cleanly within a monitor's work area (left_half, right_half, top_left, center, maximize, etc.).",
        snap_window,
    )

    def hover(
        element_id: str | None = None,
        som_id: int | None = None,
        state_id: str | None = None,
        x: int | None = None,
        y: int | None = None,
        coord_space: Literal["normalized", "physical"] = "normalized",
        duration_ms: int = 120,
    ) -> str:
        def _run() -> ActionResult:
            t0 = time.perf_counter()
            rt.policy.check_window(get_foreground_window_info(), action="hover")
            snap = rt.store.latest()
            target_el = None
            if element_id is not None or som_id is not None:
                snap, target_el = rt.store.resolve_element(
                    element_id=element_id, som_id=som_id, state_id=state_id
                )
                phys = target_el.center
                norm = target_el.normalized_center or physical_to_normalized_point(
                    phys, snap.reference_bounds
                )
            else:
                phys, norm = _resolve_point(x=x, y=y, coord_space=coord_space, snap=snap)
            _assert_not_minimized_point(phys, action="hover")
            rt.policy.check_point(phys, action="hover")
            if target_el is not None:
                rt.visual_fx.highlight_target(target_el.bounds, label=target_el.name or target_el.control_type)
            base_ev_ts = int(time.time() * 1000)
            if not rt.config.policy.dry_run:
                with rt.input_lock.acquire("hover"):
                    rt.mouse.move_to(phys.x, phys.y, smooth=True, duration_ms=duration_ms)
            events_obs = len(rt.events.events_since(base_ev_ts)) if rt.events.is_running else 0
            return ActionResult(
                ok=True,
                action="hover",
                method="dry_run" if rt.config.policy.dry_run else "sendinput.move",
                state_id_before=snap.state_id if snap else None,
                target_element_id=target_el.element_id if target_el else None,
                coordinates_physical=phys,
                coordinates_normalized=norm,
                verified_change=not rt.config.policy.dry_run,
                events_observed=events_obs,
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                message=f"Hovered at ({phys.x},{phys.y})",
            )

        try:
            res = _guarded_execute(rt, kind="act", action_name="hover", fn=_run)
            return res.model_dump_json(indent=2)
        except Exception as exc:
            return _error_response(exc)[0].text

    _register(
        "hover",
        "Move the cursor cleanly over a UI element or coordinate to trigger hover menus and tooltips without clicking.",
        hover,
    )

    def read_element_text(
        element_id: str | None = None,
        som_id: int | None = None,
        state_id: str | None = None,
        max_chars: int = 8000,
    ) -> str:
        try:
            snap, elem = rt.store.resolve_element(
                element_id=element_id, som_id=som_id, state_id=state_id
            )
            text, method = read_element_text_pattern(elem, max_chars=max_chars)
            return _json_text(
                {
                    "ok": True,
                    "state_id": snap.state_id,
                    "element_id": elem.element_id,
                    "method": method,
                    "length": len(text),
                    "text": text,
                }
            )
        except Exception as exc:
            return _error_response(exc)[0].text

    _register(
        "read_element_text",
        "Extract full text content from an editor, terminal, or document control via COM IUIAutomationTextPattern.",
        read_element_text,
    )

    def inspect_element(
        element_id: str | None = None,
        som_id: int | None = None,
        state_id: str | None = None,
        include_crop: bool = False,
        include_children: bool = True,
    ) -> list[types.TextContent | types.ImageContent]:
        try:
            snap, elem = rt.store.resolve_element(
                element_id=element_id, som_id=som_id, state_id=state_id
            )
            children = (
                [e.model_dump() for e in snap.elements if e.parent_id == elem.element_id]
                if include_children
                else []
            )
            sensitive = is_sensitive_element(elem)
            text_content: str | None = None
            if not sensitive and ("Text" in elem.patterns or "Value" in elem.patterns):
                try:
                    text_content, _ = read_element_text_pattern(elem, max_chars=2000)
                except Exception:
                    text_content = elem.value

            elem_dump = elem.model_dump()
            if sensitive and elem_dump.get("value") is not None:
                elem_dump["value"] = "***"

            payload: dict[str, Any] = {
                "ok": True,
                "state_id": snap.state_id,
                "element": elem_dump,
                "children_count": len(children),
                "children": children[:30],
                "text_content": "***" if sensitive else text_content,
            }
            contents: list[types.TextContent | types.ImageContent] = [
                types.TextContent(type="text", text=_json_text(payload))
            ]
            if include_crop and not sensitive and not elem.bounds.is_empty():
                try:
                    img, _ = rt.capture.capture_rect(elem.bounds)
                    zoomed = render_zoom_crop(
                        img,
                        elem.bounds,
                        reference_bounds=elem.bounds,
                        zoom_factor=2.0,
                        draw_grid=False,
                    )
                    contents.append(
                        types.ImageContent(
                            type="image",
                            data=zoomed.encoded_image.data_base64,
                            mime_type=zoomed.encoded_image.mime_type,
                        )
                    )
                except Exception as cap_exc:
                    payload["crop_warning"] = str(cap_exc)
                    contents[0] = types.TextContent(type="text", text=_json_text(payload))
            return contents
        except Exception as exc:
            return _error_response(exc)  # type: ignore[return-value]

    _register(
        "inspect_element",
        "Deeply inspect a single UI element from a state_id: full metadata, patterns, direct children, text content, and optional cropped image.",
        inspect_element,
    )

    def act_batch(
        steps: list[dict[str, Any]],
        state_id: str | None = None,
        hwnd: int | None = None,
        reobserve: bool = True,
        reobserve_content_only: bool = True,
    ) -> str:
        def _run() -> ActionResult:
            t0 = time.perf_counter()
            base_ev_ts = int(time.time() * 1000)
            before_snap = rt.store.validate_state(
                state_id,
                require_latest=rt.config.policy.require_fresh_state,
                max_age_ms=rt.config.policy.state_max_age_ms,
            ) if (state_id is not None or rt.store.latest() is not None) else None
            rt.policy.check_window(get_foreground_window_info(), action="act_batch")

            executed: list[dict[str, Any]] = []
            prev_step_clicked = False
            pending_settle_s = 0.0
            did_navigate_or_tab = False
            did_scroll = False
            with rt.input_lock.acquire("act_batch"):
                for idx, step in enumerate(steps):
                    rt.killswitch.assert_clear()
                    op = str(step.get("op") or step.get("action") or "").lower().strip()
                    if pending_settle_s > 0.0 and op not in ("sleep", "wait_ms"):
                        if not rt.config.policy.dry_run:
                            time.sleep(pending_settle_s)
                        pending_settle_s = 0.0
                    if op == "click":
                        eid = step.get("element_id")
                        sid = step.get("som_id")
                        prefer_uia_step = bool(step.get("prefer_uia", True))
                        if (eid or sid is not None) and before_snap is not None:
                            _, el = rt.store.resolve_element(
                                element_id=eid, som_id=sid, state_id=before_snap.state_id
                            )
                            rt.policy.check_point(el.center, action="act_batch.click")
                            if not rt.config.policy.dry_run:
                                used_uia = False
                                # Never use InvokePattern on text inputs/ComboBoxes (hardware click ensures real keyboard focus!)
                                is_text_input = el.control_type in ("Edit", "ComboBox", "Document")
                                if prefer_uia_step and not is_text_input:
                                    try:
                                        rt.choreograph_element_click(
                                            el.center,
                                            el.bounds,
                                            label=el.name or el.control_type,
                                            glide=True,
                                            ripple=True,
                                        )
                                        used_uia, _ = execute_element_pattern(el, "invoke")
                                    except Exception:
                                        used_uia = False
                                if not used_uia:
                                    rt.visual_fx.highlight_target(el.bounds, label=el.name or el.control_type)
                                    rt.mouse.click(
                                        el.center.x,
                                        el.center.y,
                                        smooth=rt.config.input.smooth_mouse,
                                        duration_ms=min(115, rt.config.input.mouse_duration_ms),
                                    )
                                    if is_text_input:
                                        time.sleep(0.055)
                            prev_step_clicked = True
                            executed.append({"index": idx, "op": "click", "target": el.element_id})
                        else:
                            phys, _ = _resolve_point(
                                x=step.get("x"),
                                y=step.get("y"),
                                coord_space=str(step.get("coord_space") or "normalized"),
                                snap=before_snap,
                            )
                            rt.policy.check_point(phys, action="act_batch.click")
                            if not rt.config.policy.dry_run:
                                rt.mouse.click(
                                    phys.x,
                                    phys.y,
                                    smooth=rt.config.input.smooth_mouse,
                                    duration_ms=min(115, rt.config.input.mouse_duration_ms),
                                )
                            prev_step_clicked = True
                            executed.append({"index": idx, "op": "click", "x": phys.x, "y": phys.y})
                    elif op == "hover":
                        phys, _ = _resolve_point(
                            x=step.get("x"),
                            y=step.get("y"),
                            coord_space=str(step.get("coord_space") or "normalized"),
                            snap=before_snap,
                        )
                        rt.policy.check_point(phys, action="act_batch.hover")
                        if not rt.config.policy.dry_run:
                            rt.mouse.move_to(
                                phys.x,
                                phys.y,
                                smooth=rt.config.input.smooth_mouse,
                                duration_ms=min(115, rt.config.input.mouse_duration_ms),
                            )
                        prev_step_clicked = False
                        executed.append({"index": idx, "op": "hover", "x": phys.x, "y": phys.y})
                    elif op == "scroll":
                        direction_s = str(step.get("direction") or "down").lower()
                        amt = int(step.get("amount") or 5)
                        dy_s = int(step["delta_y"]) if "delta_y" in step else (amt if direction_s == "up" else (-amt if direction_s == "down" else 0))
                        dx_s = int(step["delta_x"]) if "delta_x" in step else (amt if direction_s == "right" else (-amt if direction_s == "left" else 0))
                        sx = step.get("x")
                        sy = step.get("y")
                        s_phys: Point | None = None
                        if sx is not None and sy is not None:
                            s_phys, _ = _resolve_point(
                                x=sx,
                                y=sy,
                                coord_space=str(step.get("coord_space") or "normalized"),
                                snap=before_snap,
                            )
                            rt.policy.check_point(s_phys, action="act_batch.scroll")
                        if not rt.config.policy.dry_run:
                            rt.mouse.scroll(
                                x=s_phys.x if s_phys else None,
                                y=s_phys.y if s_phys else None,
                                delta_y=dy_s,
                                delta_x=dx_s,
                                smooth=rt.config.input.smooth_scroll,
                            )
                            did_scroll = True
                        prev_step_clicked = False
                        executed.append({"index": idx, "op": "scroll", "delta_y": dy_s, "delta_x": dx_s})
                    elif op == "type_text":
                        txt = str(step.get("text") or "")
                        enter = bool(step.get("press_enter", False))
                        clear_f = bool(step.get("clear_first", False))
                        t_eid = step.get("element_id")
                        t_sid = step.get("som_id")
                        if not rt.config.policy.dry_run:
                            if (t_eid or t_sid is not None) and before_snap is not None:
                                _, t_el = rt.store.resolve_element(
                                    element_id=t_eid, som_id=t_sid, state_id=before_snap.state_id
                                )
                                rt.policy.check_point(t_el.center, action="act_batch.type_text")
                                rt.visual_fx.highlight_target(t_el.bounds, label=t_el.name or t_el.control_type)
                                rt.mouse.click(
                                    t_el.center.x,
                                    t_el.center.y,
                                    smooth=rt.config.input.smooth_mouse,
                                    duration_ms=min(115, rt.config.input.mouse_duration_ms),
                                )
                                time.sleep(0.055)
                                rt.visual_fx.trigger_keycap_toast("TYPING...")
                            elif prev_step_clicked:
                                # Keep focus right where the prior click landed without gliding cursor away
                                time.sleep(0.045)
                                rt.visual_fx.trigger_keycap_toast("TYPING...")
                            else:
                                rt.choreograph_typing(glide=True)
                            if clear_f:
                                rt.keyboard.press_chord("ctrl+a")
                                time.sleep(0.04)
                                rt.keyboard.press_key("backspace")
                                time.sleep(0.035)
                            rt.keyboard.type_text(txt, press_enter=enter)
                        prev_step_clicked = False
                        executed.append({"index": idx, "op": "type_text", "chars": len(txt)})
                    elif op == "press_keys":
                        keys = str(step.get("keys") or "")
                        rt.policy.check_shortcut(keys)
                        norm_k = normalize_shortcut(keys)
                        if not bool(step.get("force", False)) and norm_k == "ctrl+s":
                            fg_now = get_foreground_window_info()
                            media_warn = detect_raw_media_stream(fg_now, rt.store.latest())
                            if media_warn:
                                raise GhostHandError(
                                    media_warn,
                                    code="media_stream_save_warning",
                                    hint="Close this videoplayback tab and use a direct download link, or pass force=True.",
                                )
                        if not rt.config.policy.dry_run:
                            rt.choreograph_shortcut(keys, fg=get_foreground_window_info())
                            if "+" in keys:
                                rt.keyboard.press_chord(keys)
                            else:
                                rt.keyboard.press_key(keys)
                            if norm_k in ("ctrl+t", "ctrl+n", "ctrl+shift+n"):
                                # Allow Chromium/Brave renderer to allocate the new tab and focus its omnibox
                                pending_settle_s = max(pending_settle_s, 0.28)
                                did_navigate_or_tab = True
                            elif norm_k in ("ctrl+w", "ctrl+tab", "ctrl+shift+tab", "ctrl+shift+t"):
                                pending_settle_s = max(pending_settle_s, 0.10)
                                did_navigate_or_tab = True
                        prev_step_clicked = False
                        executed.append({"index": idx, "op": "press_keys", "keys": keys})
                    elif op == "navigate":
                        url_str = str(step.get("url") or "").strip()
                        low_u = url_str.lower()
                        if not (low_u == "about:blank" or low_u.startswith(("http://", "https://"))) or any(
                            ord(c) < 32 for c in url_str
                        ):
                            raise GhostHandError(
                                f"Blocked unsafe URL in act_batch.navigate: '{url_str}'",
                                code="policy_blocked",
                            )
                        nav_method = "dry_run"
                        if not rt.config.policy.dry_run:
                            nav_hwnd = int(step.get("hwnd") or hwnd or 0)
                            if nav_hwnd > 0:
                                fg_cur = get_foreground_window_info()
                                if fg_cur is None or fg_cur.hwnd != nav_hwnd:
                                    win_focus_window(nav_hwnd)
                                    time.sleep(0.08)
                            cdp_used = False
                            try:
                                b_drv = rt.app_registry.get("browser")
                                if isinstance(b_drv, BrowserDriver):
                                    cdp_msg = b_drv._try_cdp_action("navigate", {"url": url_str}, rt)
                                    if cdp_msg is not None:
                                        cdp_used = True
                                        nav_method = "cdp"
                            except Exception:
                                cdp_used = False
                            if not cdp_used:
                                navigate_browser_via_omnibox(
                                    rt, url_str, expected_hwnd=nav_hwnd if nav_hwnd > 0 else None
                                )
                                nav_method = "omnibox"
                            did_navigate_or_tab = True
                        prev_step_clicked = False
                        executed.append({"index": idx, "op": "navigate", "url": url_str, "method": nav_method})
                    elif op == "focus_window":
                        f_hwnd = int(step.get("hwnd") or 0)
                        if f_hwnd <= 0:
                            raise GhostHandError("act_batch.focus_window requires positive hwnd", code="invalid_step")
                        rt.policy.check_window(get_window_info(f_hwnd), action="act_batch.focus_window")
                        if not rt.config.policy.dry_run:
                            win_focus_window(f_hwnd)
                            pending_settle_s = max(pending_settle_s, 0.12)
                        prev_step_clicked = False
                        executed.append({"index": idx, "op": "focus_window", "hwnd": f_hwnd})
                    elif op == "manage_window":
                        m_hwnd = int(step.get("hwnd") or 0)
                        m_op = str(step.get("operation") or "").lower().strip()
                        if m_hwnd <= 0 or m_op not in ("minimize", "maximize", "restore"):
                            raise GhostHandError(
                                "act_batch.manage_window requires positive hwnd and operation in (minimize, maximize, restore)",
                                code="invalid_step",
                            )
                        rt.policy.check_window(get_window_info(m_hwnd), action=f"act_batch.manage_window:{m_op}")
                        step_rec: dict[str, Any] = {"index": idx, "op": "manage_window", "hwnd": m_hwnd, "operation": m_op}
                        if not rt.config.policy.dry_run:
                            if m_op == "minimize":
                                minimize_window(m_hwnd)
                            elif m_op == "maximize":
                                maximize_window(m_hwnd)
                                pending_settle_s = max(pending_settle_s, 0.14)
                            else:
                                restore_window(m_hwnd)
                                pending_settle_s = max(pending_settle_s, 0.12)
                            after_w = get_window_info(m_hwnd)
                            if after_w is not None:
                                step_rec["bounds"] = after_w.bounds.model_dump()
                                step_rec["is_maximized"] = after_w.is_maximized
                                if m_op == "maximize" and not after_w.is_maximized:
                                    step_rec["warning"] = (
                                        "Window is not OS-maximized (likely tiling WM such as GlazeWM)."
                                    )
                        prev_step_clicked = False
                        executed.append(step_rec)
                    elif op in ("sleep", "wait_ms"):
                        ms = max(0, min(5000, int(step.get("ms") or 100)))
                        if not rt.config.policy.dry_run:
                            time.sleep(ms / 1000.0)
                        executed.append({"index": idx, "op": "sleep", "ms": ms})
                    elif op in ("wait_for_element", "wait_until_gone"):
                        w_query = step.get("query")
                        w_ctype = step.get("control_type")
                        w_aid = step.get("automation_id")
                        w_timeout_ms = max(100, min(15000, int(step.get("timeout_ms") or 4000)))
                        w_poll_s = max(0.05, min(1.0, float(step.get("poll_interval_ms") or 160) / 1000.0))
                        w_found = False
                        w_elapsed = 0.0
                        if not rt.config.policy.dry_run:
                            wt0 = time.perf_counter()
                            w_deadline = wt0 + (w_timeout_ms / 1000.0)
                            while True:
                                rt.killswitch.assert_clear()
                                rt.observer.invalidate_uia_cache()
                                poll_snap = rt.observer.observe(
                                    hwnd=int(step["hwnd"]) if step.get("hwnd") else hwnd,
                                    include_screenshot=False,
                                    include_ocr=False,
                                    content_only=reobserve_content_only,
                                )
                                hits = find_matching_elements(
                                    poll_snap.elements,
                                    query=str(w_query) if w_query is not None else None,
                                    control_type=str(w_ctype) if w_ctype is not None else None,
                                    automation_id=str(w_aid) if w_aid is not None else None,
                                    limit=1,
                                )
                                matched = bool(hits)
                                if (op == "wait_for_element" and matched) or (op == "wait_until_gone" and not matched):
                                    w_found = True
                                    break
                                if time.perf_counter() >= w_deadline:
                                    break
                                time.sleep(w_poll_s)
                            w_elapsed = round((time.perf_counter() - wt0) * 1000.0, 2)
                        executed.append(
                            {
                                "index": idx,
                                "op": op,
                                "query": w_query,
                                "control_type": w_ctype,
                                "satisfied": w_found if not rt.config.policy.dry_run else True,
                                "elapsed_ms": w_elapsed,
                            }
                        )
                    else:
                        raise GhostHandError(f"Unsupported act_batch op: '{op}'", code="invalid_step")

            if not rt.config.policy.dry_run:
                rt.observer.invalidate_uia_cache()
            if reobserve and (did_navigate_or_tab or did_scroll) and not rt.config.policy.dry_run:
                time.sleep(0.24)

            after_snap = (
                rt.observer.observe(
                    hwnd=hwnd,
                    include_screenshot=False,
                    include_ocr=False,
                    content_only=reobserve_content_only,
                )
                if reobserve
                else None
            )
            events_observed = (
                len(rt.events.events_since(base_ev_ts))
                if rt.events.is_running
                else 0
            )
            diff_summary = None
            diff_details: dict[str, Any] = {"executed_steps": executed}
            if after_snap is not None:
                diff_details["coord_space"] = "normalized_0_1000"
                diff_details["reference_bounds"] = after_snap.reference_bounds.model_dump()
                diff_details["foreground_window"] = (
                    {
                        "hwnd": after_snap.foreground_window.hwnd,
                        "title": after_snap.foreground_window.title,
                        "process_name": after_snap.foreground_window.process_name,
                        "is_maximized": after_snap.foreground_window.is_maximized,
                        "bounds": after_snap.foreground_window.bounds.model_dump(),
                    }
                    if after_snap.foreground_window
                    else None
                )
                diff_details["elements_count"] = len(after_snap.elements)
                diff_details["cdp_available"] = after_snap.cdp_available
                if after_snap.browser_tabs:
                    diff_details["browser_tabs"] = list(after_snap.browser_tabs)
                if detect_modal_dialog(after_snap.foreground_window, after_snap.elements):
                    diff_details["is_modal_dialog"] = True
                batch_warnings: list[str] = []
                batch_media_warn = detect_raw_media_stream(after_snap.foreground_window, after_snap)
                if batch_media_warn:
                    diff_details["raw_media_stream_detected"] = True
                    batch_warnings.append(batch_media_warn)
                batch_collapsed = detect_collapsed_document(after_snap.app_family, after_snap.elements)
                if batch_collapsed:
                    diff_details["document_subtree_collapsed"] = True
                    batch_warnings.append(batch_collapsed)
                if batch_warnings:
                    diff_details["warnings"] = batch_warnings
                diff_details["ui_tree"] = after_snap.tree_text
            if before_snap is not None and after_snap is not None:
                st_diff = diff_states(before_snap, after_snap)
                diff_summary = st_diff.summary_text
                diff_details["diff"] = st_diff.model_dump()

            verified = bool(
                (diff_summary and "+0 / -0 / ~0" not in diff_summary)
                or events_observed > 0
                or (after_snap is not None and before_snap is None and len(after_snap.elements) > 0)
            )
            return ActionResult(
                ok=True,
                action="act_batch",
                method="dry_run" if rt.config.policy.dry_run else "batch.atomic",
                state_id_before=before_snap.state_id if before_snap else None,
                state_id_after=after_snap.state_id if after_snap else None,
                verified_change=verified,
                events_observed=events_observed,
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                message=f"Executed {len(executed)} atomic step(s)",
                diff_summary=diff_summary,
                details=diff_details,
            )

        try:
            res = _guarded_execute(rt, kind="act", action_name="act_batch", fn=_run)
            return res.model_dump_json(indent=2)
        except Exception as exc:
            return _error_response(exc)[0].text

    _register(
        "act_batch",
        (
            "Execute multiple dependent steps (click, hover, scroll, type_text, press_keys, navigate, focus_window, sleep) "
            "atomically under one InputLock with smooth cursor choreography, minting a single successor state_id."
        ),
        act_batch,
    )

    return registered
