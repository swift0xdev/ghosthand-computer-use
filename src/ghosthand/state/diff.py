"""Structural UIA tree diffing between two UIStateSnapshots."""

from __future__ import annotations

from ghosthand.types import StateDiffSummary, UIElement, UIStateSnapshot


def _element_key(elem: UIElement) -> str:
    aid = elem.automation_id or "-"
    return f"{elem.control_type}|{aid}|{elem.name}"


def diff_states(before: UIStateSnapshot, after: UIStateSnapshot) -> StateDiffSummary:
    fg_before = before.foreground_window.hwnd if before.foreground_window else 0
    fg_after = after.foreground_window.hwnd if after.foreground_window else 0
    fg_changed = fg_before != fg_after

    before_map: dict[str, UIElement] = {}
    for el in before.elements:
        before_map.setdefault(_element_key(el), el)

    after_map: dict[str, UIElement] = {}
    for el in after.elements:
        after_map.setdefault(_element_key(el), el)

    added: list[str] = []
    removed: list[str] = []
    changed: list[str] = []

    for key, el in after_map.items():
        if key not in before_map:
            added.append(f"{el.element_id} {el.control_type} \"{el.name}\"")
        else:
            prev = before_map[key]
            diffs: list[str] = []
            if prev.value != el.value:
                diffs.append(f"value: {prev.value!r} -> {el.value!r}")
            if prev.is_enabled != el.is_enabled:
                diffs.append(f"enabled: {prev.is_enabled} -> {el.is_enabled}")
            if prev.is_focused != el.is_focused:
                diffs.append(f"focused: {prev.is_focused} -> {el.is_focused}")
            if diffs:
                changed.append(f"{el.element_id} {el.control_type} \"{el.name}\" ({'; '.join(diffs)})")

    for key, el in before_map.items():
        if key not in after_map:
            removed.append(f"{el.element_id} {el.control_type} \"{el.name}\"")

    summary_parts: list[str] = []
    if fg_changed:
        after_title = after.foreground_window.title if after.foreground_window else "none"
        summary_parts.append(f"foreground -> \"{after_title}\"")
    summary_parts.append(f"+{len(added)} / -{len(removed)} / ~{len(changed)} UI elements")

    return StateDiffSummary(
        from_state_id=before.state_id,
        to_state_id=after.state_id,
        foreground_changed=fg_changed,
        added_count=len(added),
        removed_count=len(removed),
        changed_count=len(changed),
        added_elements=tuple(added[:25]),
        removed_elements=tuple(removed[:25]),
        changed_elements=tuple(changed[:25]),
        summary_text="; ".join(summary_parts),
    )
