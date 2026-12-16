"""Repeatable latency benchmark suite for GhostHand Windows subsystems."""

from __future__ import annotations

import statistics
import time
from dataclasses import dataclass

from PIL import Image, ImageDraw, ImageFont

from ghosthand.capture.diff import diff_frames
from ghosthand.capture.encoder import encode_image
from ghosthand.capture.engine import CaptureEngine
from ghosthand.capture.som import render_som_overlay
from ghosthand.ocr.winrt_ocr import WinRTOCREngine
from ghosthand.types import Point, Rect, UIElement
from ghosthand.uia.pruner import prune_uia_nodes
from ghosthand.uia.walker import walk_uia_tree
from ghosthand.win32.monitors import enumerate_monitors
from ghosthand.win32.windows import enumerate_windows


@dataclass(frozen=True, slots=True)
class BenchmarkRow:
    operation: str
    median_ms: float
    min_ms: float
    max_ms: float
    note: str


def _bench(name: str, iterations: int, fn: object, note: str = "") -> BenchmarkRow:
    samples: list[float] = []
    for _ in range(max(1, iterations)):
        t0 = time.perf_counter()
        fn()  # type: ignore[operator]
        samples.append((time.perf_counter() - t0) * 1000.0)
    return BenchmarkRow(
        operation=name,
        median_ms=round(statistics.median(samples), 2),
        min_ms=round(min(samples), 2),
        max_ms=round(max(samples), 2),
        note=note,
    )


def run_benchmarks(iterations: int = 3) -> list[BenchmarkRow]:
    rows: list[BenchmarkRow] = []

    rows.append(_bench("win32.enumerate_monitors", iterations, enumerate_monitors))
    rows.append(_bench("win32.enumerate_windows", iterations, enumerate_windows))

    def _uia_walk_and_prune() -> None:
        raw = walk_uia_tree(max_depth=8, max_nodes=400, walk_timeout_ms=1200)
        ref = raw[0].bounds if raw and not raw[0].bounds.is_empty() else Rect(left=0, top=0, right=1920, bottom=1080)
        prune_uia_nodes(raw, reference_bounds=ref)

    rows.append(_bench("uia.walk_and_prune", iterations, _uia_walk_and_prune, note="STA COM + CacheRequest"))

    sample_a = Image.new("RGB", (1920, 1080), (20, 30, 45))
    sample_b = sample_a.copy()
    ImageDraw.Draw(sample_b).rectangle([400, 300, 700, 500], fill=(240, 240, 240))
    som_elems = [
        UIElement(
            element_id=f"e{i}",
            som_id=i,
            name=f"Btn{i}",
            control_type="Button",
            bounds=Rect(left=50 + (i * 15) % 1600, top=50 + (i * 25) % 900, right=150 + (i * 15) % 1600, bottom=90 + (i * 25) % 900),
            center=Point(x=100, y=70),
            is_interactive=True,
        )
        for i in range(1, 51)
    ]

    rows.append(
        _bench(
            "capture.som_render_50",
            iterations,
            lambda: render_som_overlay(sample_a, som_elems, reference_bounds=Rect(left=0, top=0, right=1920, bottom=1080)),
            note="50 interactive badges",
        )
    )
    rows.append(
        _bench(
            "capture.diff_frames_1080p",
            iterations,
            lambda: diff_frames(sample_a, sample_b),
            note="block-grid + dHash",
        )
    )
    rows.append(
        _bench(
            "capture.encode_webp_1600",
            iterations,
            lambda: encode_image(sample_a, image_format="webp", max_dimension=1600, quality=80),
            note="1080p -> 1600px WebP",
        )
    )

    cap = CaptureEngine()
    try:
        cap.capture_desktop()
        rows.append(_bench("capture.desktop_mss", iterations, cap.capture_desktop, note="live virtual screen"))
    except Exception:
        rows.append(BenchmarkRow("capture.desktop_mss", 0.0, 0.0, 0.0, note="skipped (isolated desktop)"))

    ocr = WinRTOCREngine()
    try:
        ocr_img = Image.new("RGB", (640, 180), (255, 255, 255))
        font: ImageFont.FreeTypeFont | ImageFont.ImageFont
        try:
            font = ImageFont.truetype("arial.ttf", 38)
        except Exception:
            font = ImageFont.load_default()
        ImageDraw.Draw(ocr_img).text((30, 60), "GhostHand Benchmark 2026", fill=(0, 0, 0), font=font)
        ocr.recognize(ocr_img, language="en-US")  # warm persistent worker
        rows.append(
            _bench(
                "ocr.winrt_warm",
                iterations,
                lambda: ocr.recognize(ocr_img, language="en-US"),
                note="warm Windows.Media.Ocr",
            )
        )
    finally:
        ocr.close()

    return rows
