"""Visual password-field redaction and JSONL audit secret scrubbing."""

from __future__ import annotations

import re
from typing import Any
from collections.abc import Sequence

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from ghosthand.types import Rect, UIElement

_SENSITIVE_FIELD_KEYWORDS: tuple[str, ...] = (
    "password",
    "passcode",
    "passphrase",
    "secret",
    "api key",
    "apikey",
    "access token",
    "auth token",
    "private key",
    "cvv",
    "cvc",
    "pin code",
    "credit card",
)

_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9._-]{16,}\b"),
    re.compile(r"(?i)\b(password|passwd|pwd|secret|api_key|token)\s*[:=]\s*['\"]?[^\s'\",;]{4,}['\"]?"),
)


def is_sensitive_element(
    elem: UIElement,
    *,
    extra_keywords: Sequence[str] = (),
) -> bool:
    """Return True if a UI element is a password or credential input field."""
    if elem.is_password:
        return True
    if elem.control_type not in ("Edit", "Document", "Custom"):
        return False
    hay = f"{elem.name} {elem.automation_id}".lower()
    keywords = (*_SENSITIVE_FIELD_KEYWORDS, *(k.lower() for k in extra_keywords))
    return any(kw in hay for kw in keywords)


def redact_sensitive_regions(
    image: Image.Image,
    elements: Sequence[UIElement],
    *,
    reference_bounds: Rect,
    extra_keywords: Sequence[str] = (),
) -> tuple[Image.Image, int]:
    """Blur and mask password/secret field bounding boxes prior to sending screenshots to LLMs."""
    targets = [
        el
        for el in elements
        if not el.is_offscreen
        and not el.bounds.is_empty()
        and is_sensitive_element(el, extra_keywords=extra_keywords)
    ]
    if not targets:
        return image, 0

    redacted = image.copy()
    draw = ImageDraw.Draw(redacted)
    font = ImageFont.load_default()
    img_w, img_h = redacted.size
    count = 0

    for el in targets:
        x1 = max(0, min(img_w - 1, el.bounds.left - reference_bounds.left))
        y1 = max(0, min(img_h - 1, el.bounds.top - reference_bounds.top))
        x2 = max(x1 + 1, min(img_w, el.bounds.right - reference_bounds.left))
        y2 = max(y1 + 1, min(img_h, el.bounds.bottom - reference_bounds.top))
        if (x2 - x1) < 4 or (y2 - y1) < 4:
            continue

        patch = redacted.crop((x1, y1, x2, y2)).filter(ImageFilter.GaussianBlur(radius=12))
        redacted.paste(patch, (x1, y1))
        draw.rectangle([x1, y1, x2 - 1, y2 - 1], fill=(15, 23, 42), outline=(239, 68, 68), width=2)
        if (x2 - x1) >= 64 and (y2 - y1) >= 16:
            draw.text((x1 + 6, y1 + 3), "[REDACTED]", fill=(248, 113, 113), font=font)
        count += 1

    return redacted, count


def scrub_secrets(text: str) -> str:
    """Replace common API tokens, bearer headers, and inline passwords with [REDACTED]."""
    out = text
    for pat in _SECRET_PATTERNS:
        out = pat.sub("[REDACTED]", out)
    return out


def scrub_dict(payload: dict[str, Any]) -> dict[str, Any]:
    """Recursively scrub string values inside a JSON-serializable audit dictionary."""
    clean: dict[str, Any] = {}
    for k, v in payload.items():
        kl = str(k).lower()
        if any(s in kl for s in ("password", "secret", "token", "api_key", "apikey")):
            clean[k] = "[REDACTED]"
        elif isinstance(v, str):
            clean[k] = scrub_secrets(v)
        elif isinstance(v, dict):
            clean[k] = scrub_dict(v)
        elif isinstance(v, list):
            clean[k] = [
                scrub_dict(item)
                if isinstance(item, dict)
                else (scrub_secrets(item) if isinstance(item, str) else item)
                for item in v
            ]
        else:
            clean[k] = v
    return clean
