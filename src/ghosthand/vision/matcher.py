"""Pure-Pillow C-accelerated coarse-to-fine multi-scale visual template matcher with IoU NMS."""

from __future__ import annotations

from collections.abc import Sequence

from PIL import Image, ImageChops

from ghosthand.types import FrozenModel, NormalizedPoint, Point, Rect
from ghosthand.win32.dpi import physical_to_normalized_point


class TemplateMatch(FrozenModel):
    bounds: Rect
    center: Point
    normalized_center: NormalizedPoint | None = None
    score: float
    scale: float


def _patch_similarity(
    hay_img: Image.Image,
    needle_img: Image.Image,
    nw: int,
    nh: int,
    ox: int,
    oy: int,
) -> float:
    """Normalized 1 - MAD/255 similarity computed via Pillow's C-level ImageChops.difference + histogram."""
    max_diff = nw * nh * 255
    if max_diff <= 0:
        return 0.0
    patch = hay_img.crop((ox, oy, ox + nw, oy + nh))
    hist = ImageChops.difference(patch, needle_img).histogram()
    total_diff = sum(val * count for val, count in enumerate(hist) if count)
    return 1.0 - (total_diff / max_diff)


def find_template_matches(
    haystack: Image.Image,
    needle: Image.Image,
    *,
    threshold: float = 0.85,
    max_matches: int = 5,
    scales: Sequence[float] = (1.0,),
    step: int = 2,
    origin: tuple[int, int] = (0, 0),
    reference_bounds: Rect | None = None,
) -> list[TemplateMatch]:
    """Locate needle inside haystack across scales using coarse-to-fine SAD matching + NMS."""
    hay_gray = haystack.convert("L")
    hw, hh = hay_gray.size
    ref = reference_bounds or Rect(
        left=origin[0], top=origin[1], right=origin[0] + hw, bottom=origin[1] + hh
    )

    candidates: list[TemplateMatch] = []
    stride = max(1, step)

    for scale in scales:
        tw = max(4, round(needle.width * scale))
        th = max(4, round(needle.height * scale))
        if tw > hw or th > hh:
            continue
        tpl_gray = needle.convert("L").resize((tw, th), Image.Resampling.BILINEAR)

        # Quick coarse downsampled search (2x) if template >= 16x16
        use_coarse = tw >= 16 and th >= 16 and hw >= 32 and hh >= 32
        coarse_candidates: list[tuple[int, int, float]] = []

        if use_coarse:
            cw, ch = max(4, tw // 2), max(4, th // 2)
            chw, chh = max(cw, hw // 2), max(ch, hh // 2)
            c_hay = hay_gray.resize((chw, chh), Image.Resampling.BILINEAR)
            c_tpl = tpl_gray.resize((cw, ch), Image.Resampling.BILINEAR)
            c_thresh = max(0.45, threshold - 0.16)
            c_stride = max(2, stride)
            for cy in range(0, chh - ch + 1, c_stride):
                for cx in range(0, chw - cw + 1, c_stride):
                    sc = _patch_similarity(c_hay, c_tpl, cw, ch, cx, cy)
                    if sc >= c_thresh:
                        coarse_candidates.append((cx * 2, cy * 2, sc))
            coarse_candidates.sort(key=lambda item: item[2], reverse=True)
            search_windows = coarse_candidates[:40]
        else:
            search_windows = [
                (x, y, 1.0)
                for y in range(0, hh - th + 1, stride)
                for x in range(0, hw - tw + 1, stride)
            ]

        fine_radius = stride * 2 if use_coarse else 0
        evaluated: set[tuple[int, int]] = set()
        for base_x, base_y, _ in search_windows:
            x_min = max(0, base_x - fine_radius)
            x_max = min(hw - tw, base_x + fine_radius)
            y_min = max(0, base_y - fine_radius)
            y_max = min(hh - th, base_y + fine_radius)

            for fy in range(y_min, y_max + 1):
                for fx in range(x_min, x_max + 1):
                    if (fx, fy) in evaluated:
                        continue
                    evaluated.add((fx, fy))
                    score = _patch_similarity(hay_gray, tpl_gray, tw, th, fx, fy)
                    if score >= threshold:
                        box = Rect(
                            left=origin[0] + fx,
                            top=origin[1] + fy,
                            right=origin[0] + fx + tw,
                            bottom=origin[1] + fy + th,
                        )
                        center = Point(x=box.center_x, y=box.center_y)
                        candidates.append(
                            TemplateMatch(
                                bounds=box,
                                center=center,
                                normalized_center=physical_to_normalized_point(center, ref),
                                score=round(score, 4),
                                scale=float(scale),
                            )
                        )

    candidates.sort(key=lambda m: m.score, reverse=True)
    kept: list[TemplateMatch] = []
    for cand in candidates:
        if len(kept) >= max_matches:
            break
        if any(cand.bounds.iou(prev.bounds) > 0.3 for prev in kept):
            continue
        kept.append(cand)
    return kept
