"""True non-intrusive background window automation via Win32 PostMessageW."""

from __future__ import annotations

from ghosthand.background.controller import (
    BackgroundController,
    pack_key_lparam,
    pack_lparam_xy,
)

__all__ = ["BackgroundController", "pack_key_lparam", "pack_lparam_xy"]
