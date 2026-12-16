"""Element search by name, control type, automation_id, regex, fuzzy score, and spatial distance."""

from __future__ import annotations

import math
import re
from difflib import SequenceMatcher
from collections.abc import Sequence

from ghosthand.types import Point, UIElement


def score_element_match(
    elem: UIElement,
    *,
    query: str | None = None,
    control_type: str | None = None,
    automation_id: str | None = None,
    interactive_only: bool = False,
    regex: bool = False,
    near_point: Point | None = None,
) -> float:
    """Compute a normalized match score (0.0..1.0+) or 0.0 if filtered out."""
    if interactive_only and not elem.is_interactive:
        return 0.0
    if control_type and elem.control_type.lower() != control_type.lower():
        return 0.0
    if automation_id and elem.automation_id.lower() != automation_id.lower():
        return 0.0

    score = 0.0
    if query:
        q = query.strip()
        hay_name = elem.name or ""
        hay_aid = elem.automation_id or ""
        if regex:
            try:
                pat = re.compile(q, re.IGNORECASE)
                if pat.search(hay_name):
                    score += 0.9
                elif pat.search(hay_aid):
                    score += 0.8
                else:
                    return 0.0
            except re.error:
                return 0.0
        else:
            ql = q.lower()
            nl = hay_name.lower()
            al = hay_aid.lower()
            if ql == nl or ql == al:
                score += 1.0
            elif ql in nl:
                score += 0.85
            elif ql in al:
                score += 0.78
            else:
                ratio = max(
                    SequenceMatcher(None, ql, nl).ratio() if nl else 0.0,
                    SequenceMatcher(None, ql, al).ratio() if al else 0.0,
                )
                if ratio < 0.45:
                    return 0.0
                score += ratio * 0.7
    else:
        score += 0.5

    if elem.is_interactive:
        score += 0.08
    if elem.is_enabled:
        score += 0.04
    if near_point is not None:
        dist = math.hypot(elem.center.x - near_point.x, elem.center.y - near_point.y)
        score += max(0.0, 0.15 - (dist / 5000.0))

    return round(score, 4)


def find_matching_elements(
    elements: Sequence[UIElement],
    *,
    query: str | None = None,
    control_type: str | None = None,
    automation_id: str | None = None,
    interactive_only: bool = False,
    regex: bool = False,
    near_point: Point | None = None,
    limit: int = 15,
) -> list[tuple[float, UIElement]]:
    scored: list[tuple[float, UIElement]] = []
    for elem in elements:
        s = score_element_match(
            elem,
            query=query,
            control_type=control_type,
            automation_id=automation_id,
            interactive_only=interactive_only,
            regex=regex,
            near_point=near_point,
        )
        if s > 0.0:
            scored.append((s, elem))
    scored.sort(key=lambda item: item[0], reverse=True)
    return scored[:limit]
