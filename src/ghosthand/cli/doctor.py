"""Comprehensive Windows diagnostics for GhostHand subsystems."""

from __future__ import annotations

import time
from dataclasses import dataclass

from PIL import Image, ImageDraw

from ghosthand.capture.engine import CaptureEngine
from ghosthand.cdp.discovery import discover_cdp_targets
from ghosthand.ocr.winrt_ocr import WinRTOCREngine
from ghosthand.uia.walker import walk_uia_tree
from ghosthand.win32.dpi import ensure_dpi_awareness, get_current_desktop_name, get_system_dpi
from ghosthand.win32.monitors import enumerate_monitors, get_virtual_screen_rect
from ghosthand.win32.virtual_desktop import VirtualDesktopBridge
from ghosthand.win32.windows import enumerate_windows


@dataclass(frozen=True, slots=True)
class DiagnosticCheck:
    subsystem: str
    status: str  # OK | WARN | FAIL
    latency_ms: float
    summary: str


def _desktop_name() -> str:
    return get_current_desktop_name()


def run_diagnostics() -> list[DiagnosticCheck]:
    checks: list[DiagnosticCheck] = []

    # 1. Desktop session & DPI
    t0 = time.perf_counter()
    dpi_mode = ensure_dpi_awareness()
    sys_dpi = get_system_dpi()
    desk = _desktop_name()
    desk_status = "OK" if desk.lower() == "default" else "WARN"
    checks.append(
        DiagnosticCheck(
            subsystem="DPI & Desktop",
            status=desk_status,
            latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            summary=f"mode={dpi_mode}, system_dpi={sys_dpi}, desktop={desk}",
        )
    )

    # 2. Monitors
    t0 = time.perf_counter()
    mons = enumerate_monitors()
    vrect = get_virtual_screen_rect()
    checks.append(
        DiagnosticCheck(
            subsystem="Monitors",
            status="OK" if mons else "FAIL",
            latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            summary=f"{len(mons)} monitor(s), virtual={vrect.width}x{vrect.height}",
        )
    )

    # 3. Windows & Virtual Desktop COM
    t0 = time.perf_counter()
    vdb = VirtualDesktopBridge()
    vdb_ok = vdb.is_available()
    wins = enumerate_windows(desktop_bridge=vdb)
    checks.append(
        DiagnosticCheck(
            subsystem="Windows & VirtualDesktop",
            status="OK" if (wins or desk.lower() != "default") else "WARN",
            latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            summary=f"{len(wins)} visible windows, IVirtualDesktopManager={'ok' if vdb_ok else 'unavailable'}",
        )
    )

    # 4. Screen Capture
    t0 = time.perf_counter()
    cap = CaptureEngine()
    wgc_cap = cap.wgc.capability()
    wgc_tag = f"wgc={wgc_cap.backend_library if wgc_cap.available else 'fallback'}"
    try:
        img, rect, cap_ms = cap.capture_desktop()
        checks.append(
            DiagnosticCheck(
                subsystem="CaptureEngine",
                status="OK",
                latency_ms=cap_ms,
                summary=f"captured {img.width}x{img.height} ({rect.left},{rect.top}), {wgc_tag}",
            )
        )
    except Exception as exc:
        checks.append(
            DiagnosticCheck(
                subsystem="CaptureEngine",
                status="WARN" if desk.lower() != "default" else "FAIL",
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                summary=f"blocked/unavailable on desktop={desk} ({wgc_tag}): {exc}",
            )
        )

    # 5. COM UI Automation
    t0 = time.perf_counter()
    try:
        nodes = walk_uia_tree(max_depth=4, max_nodes=120, walk_timeout_ms=1000)
        checks.append(
            DiagnosticCheck(
                subsystem="COM UIAutomation",
                status="OK",
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                summary=f"walked {len(nodes)} cached UIA nodes via STA COM worker",
            )
        )
    except Exception as exc:
        checks.append(
            DiagnosticCheck(
                subsystem="COM UIAutomation",
                status="FAIL",
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                summary=str(exc),
            )
        )

    # 6. WinRT Offline OCR
    t0 = time.perf_counter()
    ocr = WinRTOCREngine()
    try:
        langs = ocr.available_languages()
        sample = Image.new("RGB", (320, 90), (255, 255, 255))
        ImageDraw.Draw(sample).text((20, 25), "GhostHand", fill=(0, 0, 0))
        res = ocr.recognize(sample)
        checks.append(
            DiagnosticCheck(
                subsystem="WinRT Offline OCR",
                status="OK" if res.available else "WARN",
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                summary=f"backend={ocr.backend_name}, languages={langs or 'none'} active={res.language or 'none'}",
            )
        )
    finally:
        ocr.close()

    # 7. CDP Discovery
    t0 = time.perf_counter()
    targets = discover_cdp_targets(timeout_s=0.3)
    checks.append(
        DiagnosticCheck(
            subsystem="CDP Browser Bridge",
            status="OK",
            latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            summary=f"{len(targets)} local DevTools tab(s) discovered",
        )
    )

    return checks
