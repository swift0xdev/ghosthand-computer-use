"""Hybrid multi-modal grounding fusion combining UIA, CDP, and offline WinRT OCR."""

from __future__ import annotations

from ghosthand.grounding.fusion import (
    GroundedTarget,
    fuse_ocr_into_elements,
    resolve_text_target,
)

__all__ = ["GroundedTarget", "fuse_ocr_into_elements", "resolve_text_target"]
