"""Set-of-Mark (SoM) collision-avoidant overlay renderer for interactive UI elements."""

from __future__ import annotations

from collections.abc import Sequence

from PIL import Image, ImageDraw, ImageFont

from ghosthand.types import Rect, UIElement

# Color palette by semantic control role (RGB)
_ROLE_COLORS: dict[str, tuple[int, int, int]] = {
    "Button": (16, 185, 129),       # emerald
    "SplitButton": (16, 185, 129),
    "Edit": (59, 130, 246),         # blue
    "Document": (59, 130, 246),
    "ComboBox": (139, 92, 246),     # violet
    "CheckBox": (245, 158, 11),     # amber
    "RadioButton": (245, 158, 11),
    "MenuItem": (236, 72, 153),     # pink
    "TabItem": (20, 184, 166),      # teal
    "Hyperlink": (14, 165, 233),    # sky
    "ListItem": (99, 102, 241),     # indigo
    "TreeItem": (99, 102, 241),
}
_DEFAULT_COLOR = (239, 68, 68)      # coral red


def _color_for_type(control_type: str) -> tuple[int, int, int]:
    return _ROLE_COLORS.get(control_type, _DEFAULT_COLOR)


def render_som_overlay(
    image: Image.Image,
    elements: Sequence[UIElement],
    *,
    reference_bounds: Rect,
    max_labels: int = 120,
) -> Image.Image:
    """Draw high-contrast bounding boxes and collision-avoidant numeric tags onto a copy of image."""
    annotated = image.copy()
    draw = ImageDraw.Draw(annotated)
    font = ImageFont.load_default()
    img_w, img_h = annotated.size
    placed_badges: list[Rect] = []

    count = 0
    for elem in elements:
        if count >= max_labels:
            break
        if elem.som_id is None:
            continue
        if elem.is_offscreen or elem.bounds.is_empty():
            continue

        x1 = max(0, min(img_w - 1, elem.bounds.left - reference_bounds.left))
        y1 = max(0, min(img_h - 1, elem.bounds.top - reference_bounds.top))
        x2 = max(x1 + 1, min(img_w - 1, elem.bounds.right - reference_bounds.left))
        y2 = max(y1 + 1, min(img_h - 1, elem.bounds.bottom - reference_bounds.top))

        color = _color_for_type(elem.control_type)
        draw.rectangle([x1, y1, x2, y2], outline=color, width=2)

        label = str(elem.som_id)
        bbox = draw.textbbox((0, 0), label, font=font)
        tw = int(bbox[2] - bbox[0]) + 8
        th = int(bbox[3] - bbox[1]) + 4

        badge = _pick_badge_position(x1, y1, x2, y2, tw, th, img_w, img_h, placed_badges)
        placed_badges.append(badge)

        draw.rectangle(
            [badge.left, badge.top, badge.right, badge.bottom],
            fill=color,
            outline=(15, 23, 42),
            width=1,
        )
        draw.text((badge.left + 4, badge.top + 1), label, fill=(255, 255, 255), font=font)
        count += 1

    return annotated


def _pick_badge_position(
    x1: int,
    y1: int,
    x2: int,
    y2: int,
    tw: int,
    th: int,
    img_w: int,
    img_h: int,
    placed: list[Rect],
) -> Rect:
    candidates = [
        Rect(left=x1, top=max(0, y1 - th), right=min(img_w, x1 + tw), bottom=max(th, y1)),
        Rect(left=x1, top=y1, right=min(img_w, x1 + tw), bottom=min(img_h, y1 + th)),
        Rect(left=max(0, x2 - tw), top=max(0, y1 - th), right=x2, bottom=max(th, y1)),
        Rect(left=max(0, x2 - tw), top=min(img_h - th, y2), right=x2, bottom=min(img_h, y2 + th)),
    ]
    for cand in candidates:
        if cand.width < tw - 2 or cand.height < th - 2:
            continue
        if not any(cand.intersection(other) is not None for other in placed):
            return cand
    return candidates[0]
