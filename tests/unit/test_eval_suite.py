"""Unit tests for GhostHand's 10-case deterministic Windows evaluation suite."""

from __future__ import annotations

from ghosthand.evals import run_eval_suite


def test_eval_suite_scores_100_percent() -> None:
    scorecard = run_eval_suite()
    assert scorecard.total_cases == 20
    assert scorecard.passed_cases == 20
    assert scorecard.score_percent == 100.0
