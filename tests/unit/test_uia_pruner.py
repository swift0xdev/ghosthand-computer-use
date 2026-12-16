"""Unit tests for UIA semantic tree pruning, SoM ID numbering, compact formatting, and search."""

from __future__ import annotations

from ghosthand.types import Point, Rect
from ghosthand.uia.pruner import format_ui_tree_text, prune_uia_nodes
from ghosthand.uia.search import find_matching_elements
from ghosthand.uia.walker import RawUIANode


def _make_node(
    raw_id: int,
    parent: int | None,
    depth: int,
    ct: str,
    name: str,
    bounds: Rect,
    *,
    patterns: tuple[str, ...] = (),
    offscreen: bool = False,
    aid: str = "",
) -> RawUIANode:
    return RawUIANode(
        raw_id=raw_id,
        parent_raw_id=parent,
        depth=depth,
        name=name,
        control_type=ct,
        automation_id=aid,
        class_name="TestClass",
        value=None,
        bounds=bounds,
        is_enabled=True,
        is_offscreen=offscreen,
        is_focused=False,
        patterns=patterns,
        hwnd=100,
        runtime_id=(42, raw_id),
    )


def test_prune_removes_noise_duplicates_offscreen_and_assigns_som() -> None:
    ref = Rect(left=0, top=0, right=1000, bottom=1000)
    raw = [
        _make_node(1, None, 0, "Window", "Main", ref),
        _make_node(2, 1, 1, "Pane", "", Rect(left=0, top=0, right=500, bottom=500)),
        _make_node(3, 2, 2, "Button", "Save", Rect(left=100, top=100, right=200, bottom=140), patterns=("Invoke",), aid="btnSave"),
        # Duplicate signature should be deduped
        _make_node(4, 2, 2, "Button", "Save", Rect(left=100, top=100, right=200, bottom=140), patterns=("Invoke",), aid="btnSave"),
        # Offscreen button should be skipped
        _make_node(5, 2, 2, "Button", "Hidden", Rect(left=100, top=200, right=200, bottom=240), offscreen=True),
        _make_node(6, 2, 2, "Edit", "Query", Rect(left=300, top=100, right=600, bottom=140), patterns=("Value",)),
        _make_node(7, 2, 2, "Text", "Ready", Rect(left=10, top=900, right=120, bottom=930)),
    ]

    pruned = prune_uia_nodes(raw, reference_bounds=ref)
    names = [e.name for e in pruned]
    assert names == ["Main", "Save", "Query", "Ready"]
    # Save and Query are interactive -> som_id 1 and 2; Main and Ready -> None
    assert [e.som_id for e in pruned] == [None, 1, 2, None]

    tree_txt = format_ui_tree_text(pruned)
    assert '[#1] Button "Save"' in tree_txt
    assert '[#2] Edit "Query"' in tree_txt

    matches = find_matching_elements(pruned, query="sav", interactive_only=True, near_point=Point(x=150, y=120))
    assert matches and matches[0][1].element_id == "e2"
