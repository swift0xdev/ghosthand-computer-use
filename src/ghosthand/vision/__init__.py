"""Precision zoom-crop vision and multi-scale template matching."""

from __future__ import annotations

from ghosthand.vision.matcher import TemplateMatch, find_template_matches
from ghosthand.vision.zoom import (
    ZoomRegionResult,
    render_zoom_crop,
    zoom_normalized_to_physical,
)

__all__ = [
    "TemplateMatch",
    "ZoomRegionResult",
    "find_template_matches",
    "render_zoom_crop",
    "zoom_normalized_to_physical",
]
