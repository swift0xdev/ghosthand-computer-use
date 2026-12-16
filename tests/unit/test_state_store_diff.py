"""Unit tests for StateStore versioning, staleness enforcement, and structural UIA diffing."""

from __future__ import annotations

import time

import pytest

from ghosthand.errors import ElementNotFoundError, StaleStateError
from ghosthand.state import StateStore, diff_states
from ghosthand.types import Point, Rect, UIElement, UIStateSnapshot


def _snap(state_id: str, elements: list[UIElement], *, ts: int | None = None) -> UIStateSnapshot:
    return UIStateSnapshot(
        state_id=state_id,
        timestamp_ms=ts if ts is not None else int(time.time() * 1000),
        reference_bounds=Rect(left=0, top=0, right=1920, bottom=1080),
        elements=tuple(elements),
    )


def _el(eid: str, som: int | None, name: str, *, val: str | None = None) -> UIElement:
    return UIElement(
        element_id=eid,
        som_id=som,
        name=name,
        control_type="Button",
        automation_id=f"aid_{name}",
        value=val,
        bounds=Rect(left=10, top=10, right=100, bottom=50),
        center=Point(x=55, y=30),
        is_interactive=True,
    )


def test_state_store_staleness_and_element_lookup() -> None:
    store = StateStore(max_history=4)
    s1 = _snap(store.next_state_id(), [_el("e1", 1, "Submit")])
    store.record(s1)
    s2 = _snap(store.next_state_id(), [_el("e1", 1, "Confirm")])
    store.record(s2)

    snap, elem = store.resolve_element(som_id=1, state_id="st_0002", require_latest=True)
    assert snap.state_id == "st_0002"
    assert elem.name == "Confirm"

    with pytest.raises(StaleStateError):
        store.validate_state("st_0001", require_latest=True)

    with pytest.raises(ElementNotFoundError):
        store.resolve_element(element_id="e999", state_id="st_0002")


def test_diff_states_reports_added_removed_and_changed() -> None:
    before = _snap("st_0001", [_el("e1", 1, "Input", val="a"), _el("e2", 2, "OldBtn")])
    after = _snap("st_0002", [_el("e1", 1, "Input", val="ab"), _el("e3", 2, "NewBtn")])

    summary = diff_states(before, after)
    assert summary.added_count == 1
    assert summary.removed_count == 1
    assert summary.changed_count == 1
    assert "+1 / -1 / ~1" in summary.summary_text
