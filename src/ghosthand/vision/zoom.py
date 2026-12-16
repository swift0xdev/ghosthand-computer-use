"""Zoom-crop precision vision with labeled 0..1000 coordinate sub-grids."""

from __future__ import annotations

from PIL import Image, ImageDraw, ImageFont

from ghosthand.capture.encoder import encode_image
from ghosthand.types import EncodedImage, FrozenModel, Point, Rect


class ZoomRegionResult(FrozenModel):
    crop_bounds: Rect
    reference_bounds: Rect
    zoom_factor: float
    grid_divisions: int
    encoded_image: EncodedImage


def zoom_normalized_to_physical(nx: int, ny: int, crop_bounds: Rect) -> Point:
    """Convert 0..1000 coordinates inside a zoomed crop into exact physical desktop pixels."""
    cx = max(0, min(1000, nx))
    cy = max(0, min(1000, ny))
    px = crop_bounds.left + round(cx * max(1, crop_bounds.width) / 1000.0)
    py = crop_bounds.top + round(cy * max(1, crop_bounds.height) / 1000.0)
    px = max(crop_bounds.left, min(crop_bounds.right - 1, px))
    py = max(crop_bounds.top, min(crop_bounds.bottom - 1, py))
    return Point(x=px, y=py)


def render_zoom_crop(
    image: Image.Image,
    crop_rect: Rect,
    *,
    reference_bounds: Rect,
    zoom_factor: float = 3.0,
    draw_grid: bool = True,
    grid_divisions: int = 10,
    image_format: str = "webp",
    quality: int = 85,
) -> ZoomRegionResult:
    """Crop a desktop sub-region, upscale it, and optionally render a 0..1000 precision grid."""
    img_w, img_h = image.size
    rel_left = max(0, min(img_w - 2, crop_rect.left - reference_bounds.left))
    rel_top = max(0, min(img_h - 2, crop_rect.top - reference_bounds.top))
    rel_right = max(rel_left + 2, min(img_w, crop_rect.right - reference_bounds.left))
    rel_bottom = max(rel_top + 2, min(img_h, crop_rect.bottom - reference_bounds.top))

    actual_crop_bounds = Rect(
        left=reference_bounds.left + rel_left,
        top=reference_bounds.top + rel_top,
        right=reference_bounds.left + rel_right,
        bottom=reference_bounds.top + rel_bottom,
    )

    cropped = image.crop((rel_left, rel_top, rel_right, rel_bottom))
    factor = max(1.0, min(8.0, float(zoom_factor)))
    up_w = max(2, round(cropped.width * factor))
    up_h = max(2, round(cropped.height * factor))
    upscaled = cropped.resize((up_w, up_h), Image.Resampling.BICUBIC)

    if draw_grid and grid_divisions >= 2:
        draw = ImageDraw.Draw(upscaled)
        font = ImageFont.load_default()
        for idx in range(1, grid_divisions):
            norm_val = round(idx * 1000 / grid_divisions)
            gx = round(idx * up_w / grid_divisions)
            gy = round(idx * up_h / grid_divisions)
            draw.line([(gx, 0), (gx, up_h)], fill=(56, 189, 248), width=1)
            draw.line([(0, gy), (up_w, gy)], fill=(56, 189, 248), width=1)
            draw.text((gx + 2, 2), str(norm_val), fill=(250, 204, 21), font=font)
            draw.text((2, gy + 2), str(norm_val), fill=(250, 204, 21), font=font)

    encoded = encode_image(
        upscaled,
        image_format=image_format,  # type: ignore[arg-type]
        quality=quality,
        max_dimension=max(1600, up_w, up_h),
    )
    return ZoomRegionResult(
        crop_bounds=actual_crop_bounds,
        reference_bounds=reference_bounds,
        zoom_factor=factor,
        grid_divisions=grid_divisions,
        encoded_image=encoded,
    )
