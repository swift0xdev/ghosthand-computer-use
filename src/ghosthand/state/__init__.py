"""Versioned state snapshots, structural UIA diffing, and unified desktop observer."""

from __future__ import annotations

from ghosthand.state.diff import diff_states
from ghosthand.state.observer import DesktopObserver
from ghosthand.state.store import StateStore

__all__ = ["DesktopObserver", "StateStore", "diff_states"]
