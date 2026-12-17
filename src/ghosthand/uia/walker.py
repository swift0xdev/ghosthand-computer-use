"""Cached COM IUIAutomation tree walker with depth, node, and time budgets."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from ghosthand.errors import UIAError
from ghosthand.types import Rect
from ghosthand.uia.com import (
    CONTROL_TYPE_NAMES,
    UIA_EXPAND_COLLAPSE_PATTERN_ID,
    UIA_INVOKE_PATTERN_ID,
    UIA_RANGE_VALUE_PATTERN_ID,
    UIA_RANGE_VALUE_VALUE_PROPERTY_ID,
    UIA_RUNTIME_ID_PROPERTY_ID,
    UIA_SCROLL_PATTERN_ID,
    UIA_SELECTION_ITEM_IS_SELECTED_PROPERTY_ID,
    UIA_SELECTION_ITEM_PATTERN_ID,
    UIA_TEXT_PATTERN_ID,
    UIA_TOGGLE_PATTERN_ID,
    UIA_TOGGLE_STATE_PROPERTY_ID,
    UIA_VALUE_PATTERN_ID,
    UIA_VALUE_VALUE_PROPERTY_ID,
    UIAComWorker,
    build_cache_request,
    get_uia_worker,
)
from ghosthand.win32 import api


@dataclass(frozen=True, slots=True)
class RawUIANode:
    raw_id: int
    parent_raw_id: int | None
    depth: int
    name: str
    control_type: str
    automation_id: str
    class_name: str
    value: str | None
    bounds: Rect
    is_enabled: bool
    is_offscreen: bool
    is_focused: bool
    patterns: tuple[str, ...]
    hwnd: int
    runtime_id: tuple[int, ...]
    is_password: bool = False
    is_selected: bool = False


_PATTERN_CHECKS: tuple[tuple[int, str], ...] = (
    (UIA_INVOKE_PATTERN_ID, "Invoke"),
    (UIA_VALUE_PATTERN_ID, "Value"),
    (UIA_TOGGLE_PATTERN_ID, "Toggle"),
    (UIA_SELECTION_ITEM_PATTERN_ID, "SelectionItem"),
    (UIA_EXPAND_COLLAPSE_PATTERN_ID, "ExpandCollapse"),
    (UIA_SCROLL_PATTERN_ID, "Scroll"),
    (UIA_RANGE_VALUE_PATTERN_ID, "RangeValue"),
    (UIA_TEXT_PATTERN_ID, "Text"),
)


def _safe_rect(el: Any) -> Rect:
    try:
        r = el.CachedBoundingRectangle
        left = int(round(r.left))
        top = int(round(r.top))
        right = int(round(r.right))
        bottom = int(round(r.bottom))
        if right < left:
            right = left
        if bottom < top:
            bottom = top
        return Rect(left=left, top=top, right=right, bottom=bottom)
    except Exception:
        return Rect(left=0, top=0, right=0, bottom=0)


def _safe_runtime_id(el: Any) -> tuple[int, ...]:
    try:
        rid = el.GetCachedPropertyValue(UIA_RUNTIME_ID_PROPERTY_ID)
        if rid and isinstance(rid, (tuple, list)):
            return tuple(int(x) for x in rid)
    except Exception:
        pass
    try:
        rid = el.GetRuntimeId()
        if rid:
            return tuple(int(x) for x in rid)
    except Exception:
        pass
    return ()


def _extract_value(el: Any, patterns: tuple[str, ...]) -> str | None:
    if "Value" in patterns:
        try:
            val = el.GetCachedPropertyValue(UIA_VALUE_VALUE_PROPERTY_ID)
            if isinstance(val, str) and val != "":
                return val[:500]
        except Exception:
            pass
    if "Toggle" in patterns:
        try:
            ts = el.GetCachedPropertyValue(UIA_TOGGLE_STATE_PROPERTY_ID)
            if isinstance(ts, int) and not isinstance(ts, bool):
                return {0: "off", 1: "on", 2: "indeterminate"}.get(ts)
        except Exception:
            pass
    if "RangeValue" in patterns:
        try:
            rv = el.GetCachedPropertyValue(UIA_RANGE_VALUE_VALUE_PROPERTY_ID)
            if isinstance(rv, (int, float)) and not isinstance(rv, bool):
                return str(rv)
        except Exception:
            pass
    return None


def _detect_patterns(el: Any) -> tuple[str, ...]:
    found: list[str] = []
    for pid, name in _PATTERN_CHECKS:
        try:
            pat = el.GetCachedPattern(pid)
            # In comtypes, unsupported patterns return a NULL POINTER(IUnknown) where
            # `pat is not None` is True, while `bool(pat)` accurately checks non-NULL.
            if pat:
                found.append(name)
        except Exception:
            continue
    return tuple(found)


def walk_uia_tree(
    *,
    hwnd: int | None = None,
    max_depth: int = 14,
    max_nodes: int = 1500,
    walk_timeout_ms: int = 1500,
    include_offscreen: bool = False,
    skip_document_children: bool = False,
    worker: UIAComWorker | None = None,
    com_timeout_s: float = 8.0,
) -> list[RawUIANode]:
    """Walk the Windows UI Automation tree on a single STA COM call using CacheRequest."""
    w = worker or get_uia_worker()

    def _walk(uia: Any, uia_mod: Any) -> list[RawUIANode]:
        t0 = time.perf_counter()
        deadline = t0 + (walk_timeout_ms / 1000.0)
        cache_req = build_cache_request(uia, uia_mod)
        walker = uia.ControlViewWalker

        if hwnd is not None and hwnd > 0:
            if not api.user32.IsWindow(hwnd):
                raise UIAError(f"Window handle {hwnd} is no longer valid")
            root = uia.ElementFromHandleBuildCache(hwnd, cache_req)
        else:
            fg = int(api.user32.GetForegroundWindow() or 0)
            if fg and api.user32.IsWindow(fg):
                root = uia.ElementFromHandleBuildCache(fg, cache_req)
            else:
                root = uia.GetRootElementBuildCache(cache_req)

        if root is None:
            return []

        nodes: list[RawUIANode] = []
        # Stack items: (element, depth, parent_raw_id)
        stack: list[tuple[Any, int, int | None]] = [(root, 0, None)]
        counter = 0

        while stack and len(nodes) < max_nodes:
            if time.perf_counter() > deadline:
                break
            el, depth, parent_id = stack.pop()
            counter += 1
            raw_id = counter

            try:
                is_offscreen = bool(el.CachedIsOffscreen)
            except Exception:
                is_offscreen = False

            if is_offscreen and not include_offscreen and depth > 0:
                continue

            try:
                ct_id = int(el.CachedControlType)
            except Exception:
                ct_id = 50025
            control_type = CONTROL_TYPE_NAMES.get(ct_id, f"Control({ct_id})")

            try:
                name = str(el.CachedName or "").strip()
            except Exception:
                name = ""
            try:
                automation_id = str(el.CachedAutomationId or "").strip()
            except Exception:
                automation_id = ""
            try:
                class_name = str(el.CachedClassName or "").strip()
            except Exception:
                class_name = ""
            try:
                is_enabled = bool(el.CachedIsEnabled)
            except Exception:
                is_enabled = True
            try:
                is_focused = bool(el.CachedHasKeyboardFocus)
            except Exception:
                is_focused = False
            try:
                is_password = bool(el.CachedIsPassword)
            except Exception:
                is_password = False
            is_selected = False
            try:
                sel_val = el.GetCachedPropertyValue(UIA_SELECTION_ITEM_IS_SELECTED_PROPERTY_ID)
                if isinstance(sel_val, bool):
                    is_selected = sel_val
                elif isinstance(sel_val, int) and sel_val in (1, -1):
                    is_selected = True
            except Exception:
                is_selected = False
            try:
                el_hwnd = int(el.CachedNativeWindowHandle or 0)
            except Exception:
                el_hwnd = 0

            patterns = _detect_patterns(el)
            if not is_selected and "SelectionItem" in patterns:
                try:
                    sel_pat = el.GetCachedPattern(UIA_SELECTION_ITEM_PATTERN_ID)
                    if sel_pat:
                        is_selected = bool(sel_pat.CachedIsSelected)
                except Exception:
                    pass
            bounds = _safe_rect(el)
            value = "***" if is_password else _extract_value(el, patterns)
            runtime_id = _safe_runtime_id(el)

            nodes.append(
                RawUIANode(
                    raw_id=raw_id,
                    parent_raw_id=parent_id,
                    depth=depth,
                    name=name,
                    control_type=control_type,
                    automation_id=automation_id,
                    class_name=class_name,
                    value=value,
                    bounds=bounds,
                    is_enabled=is_enabled,
                    is_offscreen=is_offscreen,
                    is_focused=is_focused,
                    patterns=patterns,
                    hwnd=el_hwnd,
                    runtime_id=runtime_id,
                    is_password=is_password,
                    is_selected=is_selected,
                )
            )

            if depth >= max_depth:
                continue
            if skip_document_children and control_type == "Document":
                continue

            children: list[Any] = []
            try:
                child = walker.GetFirstChildElementBuildCache(el, cache_req)
                while bool(child) and len(children) < 250:
                    if time.perf_counter() > deadline:
                        break
                    children.append(child)
                    try:
                        child = walker.GetNextSiblingElementBuildCache(child, cache_req)
                    except Exception:
                        break
            except Exception:
                pass

            # Chromium virtualized React feeds (X.com, YouTube, Discord, etc.) can transiently invalidate
            # ControlViewWalker iteration on <Document> during scroll mutations. Recover using an atomic
            # FindAllBuildCache(TreeScope_Children) call (single COM snapshot, immune to mid-loop DOM churn).
            if not children and control_type == "Document" and time.perf_counter() < deadline:
                for attempt in range(2):
                    if attempt == 1:
                        time.sleep(0.12)
                        if time.perf_counter() >= deadline:
                            break
                    try:
                        arr = el.FindAllBuildCache(
                            uia_mod.TreeScope_Children, uia.ControlViewCondition, cache_req
                        )
                        if bool(arr):
                            cnt = min(int(arr.Length), 250)
                            for ci in range(cnt):
                                c_el = arr.GetElement(ci)
                                if bool(c_el):
                                    children.append(c_el)
                    except Exception:
                        pass
                    if children:
                        break

            for ch in reversed(children):
                stack.append((ch, depth + 1, raw_id))

        return nodes

    return w.run(_walk, timeout_s=com_timeout_s)
