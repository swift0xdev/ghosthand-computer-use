"""Unit tests for JSONL session recording and HTML replay generation."""

from __future__ import annotations

from pathlib import Path

from ghosthand.session import SessionRecorder, compute_session_stats, generate_html_replay, load_session_events


def test_session_recorder_and_html_replay(tmp_path: Path) -> None:
    rec = SessionRecorder(tmp_path, enabled=True, session_id="unit_sess")
    rec.record(kind="observe", action="observe_desktop", ok=True, state_id_after="st_0001", elapsed_ms=12.5)
    rec.record(
        kind="act",
        action="click_element",
        ok=False,
        state_id_before="st_0001",
        elapsed_ms=4.0,
        message="Blocked by policy",
        details={"process": "1password.exe"},
    )

    events = load_session_events(rec.log_path)
    assert len(events) == 2
    stats = compute_session_stats(events)
    assert stats.success_count == 1
    assert stats.failure_count == 1

    html_path = generate_html_replay(rec.log_path)
    assert html_path.exists()
    content = html_path.read_text(encoding="utf-8")
    assert "GhostHand Session Replay" in content
    assert "click_element" in content
    assert "Blocked by policy" in content
