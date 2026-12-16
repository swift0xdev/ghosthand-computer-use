"""Structured JSONL audit recorder and self-contained HTML replay generator."""

from __future__ import annotations

from ghosthand.session.recorder import GENESIS_HASH, SessionEvent, SessionRecorder
from ghosthand.session.replay import (
    ChainVerificationResult,
    compute_session_stats,
    generate_html_replay,
    load_session_events,
    verify_session_chain,
)

__all__ = [
    "ChainVerificationResult",
    "GENESIS_HASH",
    "SessionEvent",
    "SessionRecorder",
    "compute_session_stats",
    "generate_html_replay",
    "load_session_events",
    "verify_session_chain",
]
