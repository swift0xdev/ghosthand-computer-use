"""Live integration tests for STA COM UI Automation walker and offline WinRT OCR."""

from __future__ import annotations

import pytest
from PIL import Image, ImageDraw, ImageFont

from ghosthand.ocr.winrt_ocr import WinRTOCREngine
from ghosthand.types import Rect
from ghosthand.uia.pruner import prune_uia_nodes
from ghosthand.uia.walker import walk_uia_tree


@pytest.mark.integration
def test_live_uia_tree_walk_and_prune() -> None:
    raw = walk_uia_tree(max_depth=4, max_nodes=120, walk_timeout_ms=1000)
    assert len(raw) >= 1
    assert raw[0].depth == 0
    ref = raw[0].bounds if not raw[0].bounds.is_empty() else Rect(left=0, top=0, right=1920, bottom=1080)
    pruned = prune_uia_nodes(raw, reference_bounds=ref)
    assert len(pruned) >= 1


@pytest.mark.integration
def test_live_winrt_ocr_on_synthetic_image() -> None:
    img = Image.new("RGB", (640, 180), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("arial.ttf", 44)
    except Exception:
        font = ImageFont.load_default()
    draw.text((40, 60), "GHOSTHAND OCR 2026", fill=(0, 0, 0), font=font)

    engine = WinRTOCREngine()
    try:
        res = engine.recognize(img, language="en-US")
        if res.available:
            assert "GHOSTHAND" in res.text.upper() or "2026" in res.text
            assert len(res.lines) >= 1
        else:
            assert res.note is not None
    finally:
        engine.close()
