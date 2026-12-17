"""Direct COM UI Automation pattern execution (Invoke, Value, Toggle, Select, Expand, Scroll, Range)."""

from __future__ import annotations

from typing import Any

from ghosthand.errors import ElementNotFoundError, UIAError
from ghosthand.policy.redactor import is_sensitive_element
from ghosthand.types import UIElement
from ghosthand.uia.com import (
    UIA_EXPAND_COLLAPSE_PATTERN_ID,
    UIA_INVOKE_PATTERN_ID,
    UIA_RANGE_VALUE_PATTERN_ID,
    UIA_SCROLL_PATTERN_ID,
    UIA_SELECTION_ITEM_PATTERN_ID,
    UIA_TEXT_PATTERN_ID,
    UIA_TOGGLE_PATTERN_ID,
    UIA_VALUE_PATTERN_ID,
    UIAComWorker,
    get_uia_worker,
)
from ghosthand.win32 import api


def _locate_element(uia: Any, uia_mod: Any, elem: UIElement) -> Any:
    root = None
    if elem.hwnd and api.user32.IsWindow(elem.hwnd):
        root = uia.ElementFromHandle(elem.hwnd)
    if not root:
        fg = int(api.user32.GetForegroundWindow() or 0)
        if fg and api.user32.IsWindow(fg):
            root = uia.ElementFromHandle(fg)
    if not root:
        root = uia.GetRootElement()
    if not root:
        return None

    # Use bool(found) rather than `found is not None` because comtypes returns
    # non-None NULL POINTER(IUIAutomationElement) objects when FindFirst finds nothing.
    if elem.runtime_id:
        try:
            cond = uia.CreatePropertyCondition(30000, list(elem.runtime_id))
            found = root.FindFirst(uia_mod.TreeScope_Subtree, cond)
            if found:
                return found
        except Exception:
            pass

    if elem.automation_id:
        try:
            cond = uia.CreatePropertyCondition(30011, elem.automation_id)
            found = root.FindFirst(uia_mod.TreeScope_Subtree, cond)
            if found:
                return found
        except Exception:
            pass

    if elem.name:
        try:
            cond = uia.CreatePropertyCondition(30005, elem.name)
            found = root.FindFirst(uia_mod.TreeScope_Subtree, cond)
            if found:
                return found
        except Exception:
            pass

    try:
        pt = api.POINT(elem.center.x, elem.center.y)
        found = uia.ElementFromPoint(pt)
        if found:
            return found
    except Exception:
        pass

    return None


def execute_element_pattern(
    elem: UIElement,
    action: str,
    *,
    value: str | float | None = None,
    direction: str = "down",
    worker: UIAComWorker | None = None,
) -> tuple[bool, str]:
    """Execute a semantic UIA pattern directly without moving the mouse if supported."""
    w = worker or get_uia_worker()

    def _run(uia: Any, uia_mod: Any) -> tuple[bool, str]:
        target = _locate_element(uia, uia_mod, elem)
        if not target:
            raise ElementNotFoundError(
                f"Element {elem.element_id} ('{elem.name}') could not be re-acquired via UIA",
                hint="Re-observe desktop or fall back to coordinate click.",
            )

        act = action.lower()
        if act in ("invoke", "click"):
            pat = target.GetCurrentPattern(UIA_INVOKE_PATTERN_ID)
            if pat:
                pat.QueryInterface(uia_mod.IUIAutomationInvokePattern).Invoke()
                return True, "uia.InvokePattern.Invoke"
            sel = target.GetCurrentPattern(UIA_SELECTION_ITEM_PATTERN_ID)
            if sel:
                sel.QueryInterface(uia_mod.IUIAutomationSelectionItemPattern).Select()
                return True, "uia.SelectionItemPattern.Select"
            tog = target.GetCurrentPattern(UIA_TOGGLE_PATTERN_ID)
            if tog:
                tog.QueryInterface(uia_mod.IUIAutomationTogglePattern).Toggle()
                return True, "uia.TogglePattern.Toggle"
            return False, "no_invoke_pattern"

        if act == "toggle":
            pat = target.GetCurrentPattern(UIA_TOGGLE_PATTERN_ID)
            if not pat:
                return False, "no_toggle_pattern"
            pat.QueryInterface(uia_mod.IUIAutomationTogglePattern).Toggle()
            return True, "uia.TogglePattern.Toggle"

        if act == "select":
            pat = target.GetCurrentPattern(UIA_SELECTION_ITEM_PATTERN_ID)
            if not pat:
                return False, "no_selection_item_pattern"
            pat.QueryInterface(uia_mod.IUIAutomationSelectionItemPattern).Select()
            return True, "uia.SelectionItemPattern.Select"

        if act in ("expand", "collapse"):
            pat = target.GetCurrentPattern(UIA_EXPAND_COLLAPSE_PATTERN_ID)
            if not pat:
                return False, "no_expand_collapse_pattern"
            ec = pat.QueryInterface(uia_mod.IUIAutomationExpandCollapsePattern)
            if act == "expand":
                ec.Expand()
            else:
                ec.Collapse()
            return True, f"uia.ExpandCollapsePattern.{act}"

        if act == "set_value":
            if value is None:
                raise UIAError("set_value requires a non-None value")
            pat = target.GetCurrentPattern(UIA_VALUE_PATTERN_ID)
            if pat:
                vp = pat.QueryInterface(uia_mod.IUIAutomationValuePattern)
                vp.SetValue(str(value))
                return True, "uia.ValuePattern.SetValue"
            rpat = target.GetCurrentPattern(UIA_RANGE_VALUE_PATTERN_ID)
            if rpat:
                rv = rpat.QueryInterface(uia_mod.IUIAutomationRangeValuePattern)
                rv.SetValue(float(value))
                return True, "uia.RangeValuePattern.SetValue"
            return False, "no_value_pattern"

        if act == "scroll":
            pat = target.GetCurrentPattern(UIA_SCROLL_PATTERN_ID)
            if not pat:
                return False, "no_scroll_pattern"
            sp = pat.QueryInterface(uia_mod.IUIAutomationScrollPattern)
            # ScrollAmount: LargeDecrement=0, SmallDecrement=1, NoAmount=2, LargeIncrement=3, SmallIncrement=4
            d = direction.lower()
            h_amt, v_amt = 2, 2
            if d == "up":
                v_amt = 1
            elif d == "down":
                v_amt = 4
            elif d == "page_up":
                v_amt = 0
            elif d == "page_down":
                v_amt = 3
            elif d == "left":
                h_amt = 1
            elif d == "right":
                h_amt = 4
            sp.Scroll(h_amt, v_amt)
            return True, f"uia.ScrollPattern.Scroll({d})"

        if act == "focus":
            target.SetFocus()
            return True, "uia.SetFocus"

        return False, f"unsupported_action:{action}"

    return w.run(_run)


def read_element_text_pattern(
    elem: UIElement,
    *,
    max_chars: int = 8000,
    worker: UIAComWorker | None = None,
) -> tuple[str, str]:
    """Read full document/terminal/editor text via IUIAutomationTextPattern with Value fallback."""
    if is_sensitive_element(elem):
        return "***", "redacted.password"
    w = worker or get_uia_worker()

    def _read(uia: Any, uia_mod: Any) -> tuple[str, str]:
        target = _locate_element(uia, uia_mod, elem)
        if not target:
            raise ElementNotFoundError(
                f"Element {elem.element_id} ('{elem.name}') could not be re-acquired via UIA"
            )
        tpat = target.GetCurrentPattern(UIA_TEXT_PATTERN_ID)
        if tpat:
            tp = tpat.QueryInterface(uia_mod.IUIAutomationTextPattern)
            doc_range = tp.DocumentRange
            if doc_range:
                text = str(doc_range.GetText(max_chars) or "")
                return text, "uia.TextPattern.DocumentRange"
        vpat = target.GetCurrentPattern(UIA_VALUE_PATTERN_ID)
        if vpat:
            vp = vpat.QueryInterface(uia_mod.IUIAutomationValuePattern)
            return str(vp.CurrentValue or "")[:max_chars], "uia.ValuePattern.CurrentValue"
        return str(target.CurrentName or "")[:max_chars], "uia.CurrentName"

    return w.run(_read)
