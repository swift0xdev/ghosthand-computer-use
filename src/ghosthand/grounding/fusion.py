"""OCR-to-UIA element fusion and multi-modal semantic target resolution."""

from __future__ import annotations

from difflib import SequenceMatcher
from typing import Literal
from collections.abc import Sequence

from ghosthand.types import FrozenModel, NormalizedPoint, OCRResult, Point, Rect, UIElement, UIStateSnapshot
from ghosthand.uia.search import find_matching_elements
from ghosthand.win32.dpi import physical_to_normalized_point, physical_to_normalized_rect


class GroundedTarget(FrozenModel):
    source: Literal["uia", "ocr"]
    score: float
    label: str
    element_id: str | None = None
    som_id: int | None = None
    bounds: Rect
    center: Point
    normalized_center: NormalizedPoint


def fuse_ocr_into_elements(
    elements: Sequence[UIElement],
    ocr_result: OCRResult | None,
    *,
    reference_bounds: Rect,
    iou_threshold: float = 0.35,
    max_added: int = 60,
) -> list[UIElement]:
    """Promote non-overlapping OCR lines into synthetic interactive UIElements with SoM IDs."""
    merged = list(elements)
    if ocr_result is None or not ocr_result.available or not ocr_result.lines:
        return merged

    existing_som = [el.som_id for el in merged if el.som_id is not None]
    next_som = (max(existing_som) + 1) if existing_som else 1
    interactive_rects = [el.bounds for el in merged if el.is_interactive and not el.bounds.is_empty()]

    added = 0
    for line in ocr_result.lines:
        if added >= max_added:
            break
        txt = line.text.strip()
        if not txt or line.bounds.is_empty():
            continue
        if any(line.bounds.iou(r) >= iou_threshold for r in interactive_rects):
            continue
        # Also skip if completely contained inside an interactive UIA element with matching label
        if any(
            r.contains(line.bounds.center_x, line.bounds.center_y)
            and r.area <= max(1, line.bounds.area * 4)
            for r in interactive_rects
        ):
            continue

        added += 1
        center = Point(x=line.bounds.center_x, y=line.bounds.center_y)
        synth = UIElement(
            element_id=f"ocr_{added}",
            som_id=next_som,
            name=txt[:200],
            control_type="OCRText",
            automation_id="",
            class_name="WinRTOCR",
            value=None,
            bounds=line.bounds,
            normalized_bounds=physical_to_normalized_rect(line.bounds, reference_bounds),
            center=center,
            normalized_center=physical_to_normalized_point(center, reference_bounds),
            is_enabled=True,
            is_offscreen=False,
            is_focused=False,
            is_password=False,
            is_interactive=True,
            patterns=(),
            depth=1,
            parent_id=None,
            hwnd=0,
            runtime_id=(),
        )
        merged.append(synth)
        interactive_rects.append(line.bounds)
        next_som += 1

    return merged


def resolve_text_target(
    query: str,
    snapshot: UIStateSnapshot,
    *,
    control_type: str | None = None,
    prefer_interactive: bool = True,
) -> GroundedTarget | None:
    """Resolve a human text query across UIA elements first, then OCR words/lines."""
    q = query.strip()
    if not q:
        return None

    # 1. Search UIA (and already-fused OCR elements) first
    uia_hits = find_matching_elements(
        snapshot.elements,
        query=q,
        control_type=control_type,
        interactive_only=prefer_interactive,
        limit=5,
    )
    if not uia_hits and prefer_interactive:
        uia_hits = find_matching_elements(
            snapshot.elements,
            query=q,
            control_type=control_type,
            interactive_only=False,
            limit=5,
        )

    best_uia: GroundedTarget | None = None
    if uia_hits:
        score, el = uia_hits[0]
        src: Literal["uia", "ocr"] = "ocr" if el.control_type == "OCRText" else "uia"
        best_uia = GroundedTarget(
            source=src,
            score=score,
            label=el.name or el.automation_id,
            element_id=el.element_id,
            som_id=el.som_id,
            bounds=el.bounds,
            center=el.center,
            normalized_center=el.normalized_center
            or physical_to_normalized_point(el.center, snapshot.reference_bounds),
        )
        if score >= 0.85:
            return best_uia

    # 2. Fall back to raw WinRT OCR lines/words if present
    best_ocr: GroundedTarget | None = None
    if snapshot.ocr is not None and snapshot.ocr.available:
        ql = q.lower()
        best_score = 0.0
        for line in snapshot.ocr.lines:
            candidates = [(line.text, line.bounds)] + [(w.text, w.bounds) for w in line.words]
            for text_val, bounds in candidates:
                tl = text_val.strip().lower()
                if not tl or bounds.is_empty():
                    continue
                if ql == tl:
                    sc = 0.98
                elif ql in tl:
                    sc = 0.84
                else:
                    sc = SequenceMatcher(None, ql, tl).ratio() * 0.72
                if sc > best_score and sc >= 0.55:
                    best_score = sc
                    center = Point(x=bounds.center_x, y=bounds.center_y)
                    best_ocr = GroundedTarget(
                        source="ocr",
                        score=round(sc, 4),
                        label=text_val.strip(),
                        bounds=bounds,
                        center=center,
                        normalized_center=physical_to_normalized_point(
                            center, snapshot.reference_bounds
                        ),
                    )

    if best_uia and best_ocr:
        return best_uia if best_uia.score >= best_ocr.score else best_ocr
    return best_uia or best_ocr
