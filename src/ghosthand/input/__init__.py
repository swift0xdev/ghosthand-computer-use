"""Hardware-scancode SendInput mouse/keyboard controllers and post-action verification."""

from __future__ import annotations

from ghosthand.input.keyboard import KeyboardController
from ghosthand.input.mouse import MouseController
from ghosthand.input.scancodes import KeySpec, parse_key_chord, resolve_key
from ghosthand.input.spatial_tracker import (
    ShortcutTargetResolver,
    SpatialTarget,
    format_keycap_label,
    normalize_shortcut,
)
from ghosthand.input.verifier import ActionVerifier, VerificationOutcome

__all__ = [
    "ActionVerifier",
    "KeySpec",
    "KeyboardController",
    "MouseController",
    "ShortcutTargetResolver",
    "SpatialTarget",
    "VerificationOutcome",
    "format_keycap_label",
    "normalize_shortcut",
    "parse_key_chord",
    "resolve_key",
]
