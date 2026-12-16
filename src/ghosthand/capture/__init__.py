"""Fast Windows screen/window capture, frame diffing, Set-of-Mark rendering, and encoding."""

from __future__ import annotations

from ghosthand.capture.diff import compute_dhash, diff_frames, hamming_distance
from ghosthand.capture.encoder import encode_image
from ghosthand.capture.engine import CaptureEngine
from ghosthand.capture.som import render_som_overlay
from ghosthand.capture.wgc import WGCCapability, WGCCaptureBackend, probe_wgc_capability

__all__ = [
    "CaptureEngine",
    "WGCCapability",
    "WGCCaptureBackend",
    "compute_dhash",
    "diff_frames",
    "encode_image",
    "hamming_distance",
    "probe_wgc_capability",
    "render_som_overlay",
]
