"""Unified DesktopObserver with parallel UIA/Capture, coordinate alignment, OCR fusion, PII redaction, and delta mode."""

from __future__ import annotations

import asyncio
import concurrent.futures
import time

from PIL import Image

from ghosthand.capture.diff import compute_dhash, hamming_distance
from ghosthand.capture.encoder import encode_image
from ghosthand.capture.engine import CaptureEngine
from ghosthand.capture.som import render_som_overlay
from ghosthand.cdp.client import CDPClient
from ghosthand.cdp.discovery import discover_cdp_targets
from ghosthand.config import GhostHandConfig
from ghosthand.grounding.fusion import fuse_ocr_into_elements
from ghosthand.ocr.winrt_ocr import WinRTOCREngine
from ghosthand.policy.redactor import redact_sensitive_regions
from ghosthand.state.diff import diff_states
from ghosthand.state.store import StateStore
from ghosthand.types import (
    CDPAXNode,
    CDPTargetInfo,
    EncodedImage,
    OCRResult,
    Rect,
    UIStateSnapshot,
)
from ghosthand.uia.adapters import detect_app_family
from ghosthand.uia.pruner import extract_browser_tabs, format_ui_tree_text, prune_uia_nodes
from ghosthand.uia.walker import walk_uia_tree
from ghosthand.win32.dpi import ensure_dpi_awareness
from ghosthand.win32.events import WinEventMonitor
from ghosthand.win32.monitors import enumerate_monitors, get_virtual_screen_rect
from ghosthand.win32.virtual_desktop import VirtualDesktopBridge
from ghosthand.win32.windows import (
    enumerate_windows,
    get_foreground_window_info,
    get_window_info,
)


class DesktopObserver:
    """Produces versioned UIStateSnapshots combining semantic UIA + OCR fusion + CDP + redacted SoM vision."""

    def __init__(
        self,
        config: GhostHandConfig,
        store: StateStore,
        capture_engine: CaptureEngine,
        ocr_engine: WinRTOCREngine,
        virtual_desktop: VirtualDesktopBridge,
        event_monitor: WinEventMonitor | None = None,
    ) -> None:
        self._cfg = config
        self._store = store
        self._capture = capture_engine
        self._ocr = ocr_engine
        self._vdb = virtual_desktop
        self._events = event_monitor
        self._uia_cache_key: tuple[int, int, bool, str] | None = None
        self._uia_cache_ev_ts: int = -1
        self._uia_cache_perf_ts: float = 0.0
        self._uia_cache_nodes: list = []

    def invalidate_uia_cache(self) -> None:
        """Drop cached raw UIA nodes so the next observe reflects post-action DOM/scroll changes."""
        self._uia_cache_key = None
        self._uia_cache_ev_ts = -1
        self._uia_cache_perf_ts = 0.0
        self._uia_cache_nodes = []

    def observe(
        self,
        *,
        hwnd: int | None = None,
        monitor_index: int | None = None,
        include_screenshot: bool = True,
        include_som: bool | None = None,
        include_ocr: bool = False,
        include_cdp: bool = False,
        diff_only: bool = False,
        content_only: bool = False,
        max_depth: int | None = None,
    ) -> UIStateSnapshot:
        ensure_dpi_awareness()
        t_total0 = time.perf_counter()

        monitors = tuple(enumerate_monitors())
        windows = tuple(enumerate_windows(desktop_bridge=self._vdb))
        fg_win = get_foreground_window_info()

        target_win = get_window_info(hwnd) if hwnd else fg_win
        app_adapter = detect_app_family(target_win)

        # Determine exact capture target bounds BEFORE pruning so UIA normalized coords match screenshot 1:1
        if hwnd and target_win is not None and not target_win.is_minimized and not target_win.bounds.is_empty():
            planned_ref = target_win.bounds
        elif monitor_index is not None:
            mon = next((m for m in monitors if m.index == monitor_index), None)
            planned_ref = mon.bounds if mon else get_virtual_screen_rect()
        else:
            planned_ref = get_virtual_screen_rect()

        # Run COM UIA walk (on dedicated STA thread) and Screen Capture in parallel
        effective_depth = max_depth or min(self._cfg.uia.max_depth, app_adapter.recommended_max_depth)
        effective_hwnd = hwnd or (target_win.hwnd if target_win is not None else 0)
        target_title = target_win.title if target_win is not None else ""
        cache_key = (effective_hwnd, effective_depth, self._cfg.uia.include_offscreen, target_title)

        def _event_ts() -> int:
            if self._events is None or not self._events.is_running:
                return -1
            raw_s = (
                self._events.latest_structural_timestamp_ms()
                if hasattr(self._events, "latest_structural_timestamp_ms")
                else None
            )
            return raw_s if isinstance(raw_s, int) else int(self._events.latest_timestamp_ms())

        def _do_uia() -> tuple[list, float]:
            t0 = time.perf_counter()
            if (
                effective_hwnd > 0
                and self._events is not None
                and self._events.is_running
                and self._uia_cache_key == cache_key
                and self._uia_cache_nodes
                and (t0 - self._uia_cache_perf_ts) <= 1.5
            ):
                cur_ev_ts = _event_ts()
                if cur_ev_ts == self._uia_cache_ev_ts:
                    return list(self._uia_cache_nodes), round((time.perf_counter() - t0) * 1000.0, 2)

            ev_before = _event_ts()
            nodes = walk_uia_tree(
                hwnd=hwnd,
                max_depth=effective_depth,
                max_nodes=self._cfg.uia.max_nodes,
                walk_timeout_ms=self._cfg.uia.walk_timeout_ms,
                include_offscreen=self._cfg.uia.include_offscreen,
                com_timeout_s=self._cfg.uia.com_call_timeout_s,
            )
            # Chromium lazily initializes or transiently detaches its UIA <Document> subtree after
            # navigation or virtualized React scroll. If a browser Window returned either 0 Document
            # nodes OR only childless Document node(s), retry once after a brief settle.
            def _chromium_doc_unhealthy(node_list: list) -> bool:
                if (
                    app_adapter.family != "chromium"
                    or target_win is None
                    or target_win.is_minimized
                    or not target_title.strip()
                    or len(node_list) < 2
                    or node_list[0].control_type != "Window"
                ):
                    return False
                doc_ids = {n.raw_id for n in node_list if n.control_type == "Document"}
                if not doc_ids:
                    return True
                return not any(n.parent_raw_id in doc_ids for n in node_list)

            is_chromium_missing_doc = _chromium_doc_unhealthy(nodes)
            if is_chromium_missing_doc:
                time.sleep(0.30)
                retry_nodes = walk_uia_tree(
                    hwnd=hwnd,
                    max_depth=effective_depth,
                    max_nodes=self._cfg.uia.max_nodes,
                    walk_timeout_ms=self._cfg.uia.walk_timeout_ms,
                    include_offscreen=self._cfg.uia.include_offscreen,
                    com_timeout_s=self._cfg.uia.com_call_timeout_s,
                )
                if len(retry_nodes) >= len(nodes):
                    nodes = retry_nodes
                is_chromium_missing_doc = _chromium_doc_unhealthy(nodes)

            if effective_hwnd > 0 and ev_before >= 0 and not is_chromium_missing_doc:
                self._uia_cache_key = cache_key
                self._uia_cache_ev_ts = ev_before
                self._uia_cache_perf_ts = time.perf_counter()
                self._uia_cache_nodes = list(nodes)
            return nodes, round((time.perf_counter() - t0) * 1000.0, 2)

        def _do_capture() -> tuple[Image.Image | None, Rect, float, str | None]:
            if not (include_screenshot or include_ocr):
                return None, planned_ref, 0.0, None
            try:
                if hwnd:
                    img, bounds, ms = self._capture.capture_window(hwnd)
                elif monitor_index is not None:
                    img, bounds, ms = self._capture.capture_monitor(monitor_index)
                else:
                    img, bounds, ms = self._capture.capture_desktop()
                return img, bounds, ms, None
            except Exception as exc:
                return None, planned_ref, 0.0, str(exc)

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            fut_uia = pool.submit(_do_uia)
            fut_cap = pool.submit(_do_capture)
            raw_nodes, uia_ms = fut_uia.result()
            raw_image, ref_bounds, capture_ms, capture_warning = fut_cap.result()

        # Always preserve lightweight browser tab metadata even when content_only=True strips chrome
        browser_tabs = (
            tuple(extract_browser_tabs(raw_nodes))
            if app_adapter.family == "chromium"
            else ()
        )

        # Prune UIA nodes directly against final ref_bounds with app-family noise filtering
        pruned_list = prune_uia_nodes(
            raw_nodes,
            reference_bounds=ref_bounds,
            max_elements=self._cfg.uia.max_pruned_elements,
            include_offscreen=self._cfg.uia.include_offscreen,
            extra_noise_classes=app_adapter.noise_classes,
            content_only=content_only,
        )

        # Optional offline WinRT OCR + Hybrid OCR-to-UIA element fusion
        ocr_res: OCRResult | None = None
        if include_ocr and raw_image is not None:
            ocr_res = self._ocr.recognize(
                raw_image,
                origin=(ref_bounds.left, ref_bounds.top),
                reference_bounds=ref_bounds,
            )
            pruned_list = fuse_ocr_into_elements(
                pruned_list,
                ocr_res,
                reference_bounds=ref_bounds,
            )

        elements = tuple(pruned_list)
        tree_text = format_ui_tree_text(
            elements, max_lines=self._cfg.uia.max_pruned_elements
        )

        # Compute perceptual frame hash
        dhash: int | None = compute_dhash(raw_image) if raw_image is not None else None

        # Delta observation check (saves ~90% tokens when desktop state has not changed)
        prev = self._store.latest()
        is_unchanged = False
        delta_summary: str | None = None
        if diff_only and prev is not None and prev.scope_hwnd == hwnd:
            provisional = UIStateSnapshot(
                state_id="provisional",
                timestamp_ms=int(time.time() * 1000),
                scope_hwnd=hwnd,
                reference_bounds=ref_bounds,
                foreground_window=fg_win,
                elements=elements,
            )
            st_diff = diff_states(prev, provisional)
            delta_summary = st_diff.summary_text
            visual_same = (
                dhash is None
                or prev.frame_dhash is None
                or hamming_distance(dhash, prev.frame_dhash) == 0
            )
            uia_same = (
                not st_diff.foreground_changed
                and st_diff.added_count == 0
                and st_diff.removed_count == 0
                and st_diff.changed_count == 0
            )
            if visual_same and uia_same:
                is_unchanged = True

        # Visual password redaction + SoM overlay + encoding
        encoded: EncodedImage | None = None
        redacted_regions = 0
        use_som = self._cfg.capture.som_enabled if include_som is None else include_som

        if include_screenshot and raw_image is not None and not is_unchanged:
            working_img = raw_image
            if self._cfg.policy.redact_passwords and elements:
                working_img, redacted_regions = redact_sensitive_regions(
                    working_img,
                    elements,
                    reference_bounds=ref_bounds,
                )
            to_encode = (
                render_som_overlay(
                    working_img,
                    elements,
                    reference_bounds=ref_bounds,
                    max_labels=self._cfg.capture.som_max_labels,
                )
                if use_som and elements
                else working_img
            )
            encoded = encode_image(
                to_encode,
                image_format=self._cfg.capture.image_format,
                quality=self._cfg.capture.quality,
                max_dimension=self._cfg.capture.max_dimension,
            )

        # Optional CDP discovery & AXTree snapshot + fast cached cdp_available probe
        cdp_targets: tuple[CDPTargetInfo, ...] = ()
        cdp_nodes: tuple[CDPAXNode, ...] = ()
        cdp_available = False
        if self._cfg.cdp.enabled and (include_cdp or app_adapter.prefers_cdp):
            probe_timeout = self._cfg.cdp.connect_timeout_s if include_cdp else 0.06
            found_targets = discover_cdp_targets(
                self._cfg.cdp.ports,
                timeout_s=probe_timeout,
                cache_ttl_s=0.0 if include_cdp else 5.0,
            )
            cdp_available = bool(found_targets)
            if include_cdp:
                cdp_targets = tuple(found_targets)
                if found_targets:
                    try:
                        cdp_nodes = tuple(self._fetch_cdp_ax(found_targets[0].ws_url))
                    except Exception:
                        cdp_nodes = ()

        total_ms = round((time.perf_counter() - t_total0) * 1000.0, 2)
        snap = UIStateSnapshot(
            state_id=self._store.next_state_id(),
            timestamp_ms=int(time.time() * 1000),
            scope_hwnd=hwnd,
            reference_bounds=ref_bounds,
            app_family=app_adapter.family,
            monitors=monitors,
            windows=windows,
            foreground_window=fg_win,
            elements=elements,
            browser_tabs=browser_tabs,
            cdp_available=cdp_available,
            tree_text="(unchanged)" if is_unchanged else tree_text,
            ocr=ocr_res,
            cdp_targets=cdp_targets,
            cdp_nodes=cdp_nodes,
            screenshot=encoded,
            frame_dhash=dhash,
            redacted_regions=redacted_regions,
            capture_warning=capture_warning,
            is_unchanged=is_unchanged,
            delta_summary=delta_summary,
            capture_ms=capture_ms,
            uia_ms=uia_ms,
            total_ms=total_ms,
        )
        return self._store.record(snap)

    def _fetch_cdp_ax(self, ws_url: str) -> list[CDPAXNode]:
        async def _go() -> list[CDPAXNode]:
            client = CDPClient(
                ws_url,
                timeout_s=self._cfg.cdp.connect_timeout_s,
                allowed_ports=self._cfg.cdp.ports,
            )
            return await client.get_ax_tree(max_nodes=100)

        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None

        if loop and loop.is_running():
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                return pool.submit(lambda: asyncio.run(_go())).result(timeout=5.0)
        return asyncio.run(_go())
