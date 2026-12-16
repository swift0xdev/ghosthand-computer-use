"""Unit tests for frame diffing, dHash, SoM rendering, and adaptive image encoding."""

from __future__ import annotations

from PIL import Image, ImageDraw

from ghosthand.capture.diff import compute_dhash, diff_frames, hamming_distance
from ghosthand.capture.encoder import encode_image
from ghosthand.capture.som import render_som_overlay
from ghosthand.types import Point, Rect, UIElement


def test_diff_frames_identical_vs_modified() -> None:
    img1 = Image.new("RGB", (320, 240), (20, 30, 40))
    img2 = img1.copy()

    same = diff_frames(img1, img2)
    assert not same.changed
    assert same.change_ratio == 0.0
    assert same.dirty_rects == ()
    assert same.dhash_distance == 0

    draw = ImageDraw.Draw(img2)
    draw.rectangle([100, 80, 180, 140], fill=(240, 240, 240))
    changed = diff_frames(img1, img2, origin_offset=(10, 20))
    assert changed.changed
    assert changed.change_ratio > 0.05
    assert len(changed.dirty_rects) >= 1
    assert changed.dirty_rects[0].left >= 10
    assert changed.dirty_rects[0].top >= 20


def test_dhash_similarity() -> None:
    img = Image.new("RGB", (200, 100), (10, 10, 10))
    draw = ImageDraw.Draw(img)
    draw.rectangle([20, 20, 90, 80], fill=(255, 255, 255))
    h1 = compute_dhash(img)
    h2 = compute_dhash(img.copy())
    assert hamming_distance(h1, h2) == 0


def test_som_overlay_and_encoder_scaling() -> None:
    base = Image.new("RGB", (2400, 1200), (30, 41, 59))
    elements = [
        UIElement(
            element_id="e1",
            som_id=1,
            name="Save",
            control_type="Button",
            bounds=Rect(left=100, top=100, right=220, bottom=140),
            center=Point(x=160, y=120),
            is_interactive=True,
        ),
        UIElement(
            element_id="e2",
            som_id=2,
            name="Search",
            control_type="Edit",
            bounds=Rect(left=110, top=105, right=350, bottom=145),
            center=Point(x=230, y=125),
            is_interactive=True,
        ),
    ]
    annotated = render_som_overlay(
        base,
        elements,
        reference_bounds=Rect(left=0, top=0, right=2400, bottom=1200),
    )
    assert annotated.size == base.size
    assert annotated.tobytes() != base.tobytes()

    encoded = encode_image(annotated, image_format="webp", max_dimension=1200, quality=75)
    assert encoded.width == 1200
    assert encoded.height == 600
    assert encoded.original_width == 2400
    assert abs(encoded.scale_x - 0.5) < 0.01
    assert encoded.byte_size > 100
