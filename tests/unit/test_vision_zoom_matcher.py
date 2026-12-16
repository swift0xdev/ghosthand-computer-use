"""Unit tests for Zoom-Crop Precision Vision and pure-Pillow visual template matching."""

from __future__ import annotations

from PIL import Image, ImageDraw

from ghosthand.types import Point, Rect
from ghosthand.vision import (
    find_template_matches,
    render_zoom_crop,
    zoom_normalized_to_physical,
)


def test_zoom_crop_and_coordinate_inversion() -> None:
    base = Image.new("RGB", (1000, 800), (15, 23, 42))
    draw = ImageDraw.Draw(base)
    draw.rectangle([250, 150, 350, 250], fill=(16, 185, 129))

    crop_rect = Rect(left=200, top=100, right=400, bottom=300)
    res = render_zoom_crop(
        base,
        crop_rect,
        reference_bounds=Rect(left=0, top=0, right=1000, bottom=800),
        zoom_factor=3.0,
        draw_grid=True,
        grid_divisions=10,
    )
    assert res.crop_bounds == crop_rect
    assert res.encoded_image.width == 600
    assert res.encoded_image.height == 600

    center_pt = zoom_normalized_to_physical(500, 500, res.crop_bounds)
    assert center_pt == Point(x=300, y=200)


def test_find_template_matches_locates_icon() -> None:
    hay = Image.new("RGB", (320, 220), (25, 30, 45))
    draw = ImageDraw.Draw(hay)
    draw.rectangle([180, 90, 220, 130], fill=(245, 158, 11), outline=(255, 255, 255))
    draw.ellipse([190, 100, 210, 120], fill=(59, 130, 246))

    needle = hay.crop((180, 90, 220, 130))
    matches = find_template_matches(hay, needle, threshold=0.9, origin=(100, 50))
    assert len(matches) >= 1
    hit = matches[0]
    assert hit.score >= 0.95
    assert abs(hit.bounds.left - 280) <= 2
    assert abs(hit.bounds.top - 140) <= 2
