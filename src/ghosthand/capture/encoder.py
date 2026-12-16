"""Adaptive token-budget image encoder returning base64 and exact scale metadata."""

from __future__ import annotations

import base64
import io
from typing import Literal

from PIL import Image

from ghosthand.types import EncodedImage

_MIME_MAP = {
    "webp": "image/webp",
    "jpeg": "image/jpeg",
    "png": "image/png",
}


def encode_image(
    image: Image.Image,
    *,
    image_format: Literal["webp", "jpeg", "png"] = "webp",
    quality: int = 80,
    max_dimension: int = 1600,
) -> EncodedImage:
    """Scale down oversized screenshots cleanly and encode to base64 with scale metadata."""
    orig_w, orig_h = image.size
    target = image
    if max(orig_w, orig_h) > max_dimension:
        ratio = max_dimension / float(max(orig_w, orig_h))
        new_w = max(1, round(orig_w * ratio))
        new_h = max(1, round(orig_h * ratio))
        target = image.resize((new_w, new_h), Image.Resampling.BILINEAR)

    out_w, out_h = target.size
    buf = io.BytesIO()
    if image_format == "png":
        target.save(buf, format="PNG", compress_level=1)
    elif image_format == "jpeg":
        target.convert("RGB").save(buf, format="JPEG", quality=quality, optimize=False, subsampling="4:2:0")
    else:
        target.save(buf, format="WEBP", quality=quality, method=0)

    raw = buf.getvalue()
    b64 = base64.b64encode(raw).decode("ascii")
    return EncodedImage(
        format=image_format,
        mime_type=_MIME_MAP[image_format],
        data_base64=b64,
        width=out_w,
        height=out_h,
        original_width=orig_w,
        original_height=orig_h,
        scale_x=round(out_w / max(1, orig_w), 6),
        scale_y=round(out_h / max(1, orig_h), 6),
        byte_size=len(raw),
    )
