"""Unit tests for CDP Accessibility tree parsing."""

from __future__ import annotations

from ghosthand.cdp.client import parse_cdp_ax_tree


def test_parse_cdp_ax_tree_filters_ignored_and_extracts_controls() -> None:
    raw_nodes = [
        {"nodeId": "1", "ignored": True, "role": {"value": "generic"}},
        {"nodeId": "2", "ignored": False, "role": {"value": "generic"}, "name": {"value": ""}},
        {
            "nodeId": "3",
            "ignored": False,
            "role": {"value": "button"},
            "name": {"value": "Sign In"},
            "backendDOMNodeId": 99,
            "properties": [{"name": "focusable", "value": {"value": True}}],
        },
        {
            "nodeId": "4",
            "ignored": False,
            "role": {"value": "textbox"},
            "name": {"value": "Email"},
            "value": {"value": "dev@example.com"},
            "backendDOMNodeId": 105,
            "properties": [],
        },
    ]
    parsed = parse_cdp_ax_tree(raw_nodes)
    assert len(parsed) == 2
    assert parsed[0].role == "button"
    assert parsed[0].name == "Sign In"
    assert parsed[0].focusable is True
    assert parsed[1].role == "textbox"
    assert parsed[1].value == "dev@example.com"
