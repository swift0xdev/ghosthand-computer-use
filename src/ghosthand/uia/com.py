"""Dedicated STA COM worker thread hosting CUIAutomation and CacheRequest builders."""

from __future__ import annotations

import concurrent.futures
import queue
import threading
from collections.abc import Callable
from typing import Any, TypeVar

import comtypes
import comtypes.client

from ghosthand.errors import UIAError
from ghosthand.win32 import api
from ghosthand.win32.dpi import ensure_dpi_awareness

T = TypeVar("T")

# Standard UIA Property IDs & Pattern IDs (from UIAutomationClient.h)
UIA_RUNTIME_ID_PROPERTY_ID = 30000
UIA_BOUNDING_RECTANGLE_PROPERTY_ID = 30001
UIA_PROCESS_ID_PROPERTY_ID = 30002
UIA_CONTROL_TYPE_PROPERTY_ID = 30003
UIA_NAME_PROPERTY_ID = 30005
UIA_HAS_KEYBOARD_FOCUS_PROPERTY_ID = 30008
UIA_IS_ENABLED_PROPERTY_ID = 30010
UIA_AUTOMATION_ID_PROPERTY_ID = 30011
UIA_CLASS_NAME_PROPERTY_ID = 30012
UIA_IS_PASSWORD_PROPERTY_ID = 30019
UIA_NATIVE_WINDOW_HANDLE_PROPERTY_ID = 30020
UIA_IS_OFFSCREEN_PROPERTY_ID = 30022
UIA_VALUE_VALUE_PROPERTY_ID = 30045
UIA_RANGE_VALUE_VALUE_PROPERTY_ID = 30047
UIA_SELECTION_ITEM_IS_SELECTED_PROPERTY_ID = 30079
UIA_TOGGLE_STATE_PROPERTY_ID = 30086

UIA_INVOKE_PATTERN_ID = 10000
UIA_SELECTION_PATTERN_ID = 10001
UIA_VALUE_PATTERN_ID = 10002
UIA_RANGE_VALUE_PATTERN_ID = 10003
UIA_SCROLL_PATTERN_ID = 10004
UIA_EXPAND_COLLAPSE_PATTERN_ID = 10005
UIA_SELECTION_ITEM_PATTERN_ID = 10010
UIA_TOGGLE_PATTERN_ID = 10015
UIA_TEXT_PATTERN_ID = 10014

CONTROL_TYPE_NAMES: dict[int, str] = {
    50000: "Button",
    50001: "Calendar",
    50002: "CheckBox",
    50003: "ComboBox",
    50004: "Edit",
    50005: "Hyperlink",
    50006: "Image",
    50007: "ListItem",
    50008: "List",
    50009: "Menu",
    50010: "MenuBar",
    50011: "MenuItem",
    50012: "ProgressBar",
    50013: "RadioButton",
    50014: "ScrollBar",
    50015: "Slider",
    50016: "Spinner",
    50017: "StatusBar",
    50018: "Tab",
    50019: "TabItem",
    50020: "Text",
    50021: "ToolBar",
    50022: "ToolTip",
    50023: "Tree",
    50024: "TreeItem",
    50025: "Custom",
    50026: "Group",
    50027: "Thumb",
    50028: "DataGrid",
    50029: "DataItem",
    50030: "Document",
    50031: "SplitButton",
    50032: "Window",
    50033: "Pane",
    50034: "Header",
    50035: "HeaderItem",
    50036: "Table",
    50037: "TitleBar",
    50038: "Separator",
    50039: "SemanticZoom",
    50040: "AppBar",
}


class UIAComWorker:
    """Single-threaded COM STA executor guaranteeing thread-safe IUIAutomation access."""

    def __init__(self) -> None:
        self._tasks: queue.Queue[
            tuple[Callable[[Any, Any], Any], concurrent.futures.Future[Any]] | None
        ] = queue.Queue()
        self._ready = threading.Event()
        self._init_error: Exception | None = None
        self._thread = threading.Thread(
            target=self._worker_main, name="ghosthand-uia-sta", daemon=True
        )
        self._thread.start()
        self._ready.wait(timeout=5.0)

    def _worker_main(self) -> None:
        # Ensure Per-Monitor V2 DPI awareness on both process and STA thread BEFORE initializing COM UIA
        # so CachedBoundingRectangle always returns physical desktop pixels on 125%/150%/200% displays.
        ensure_dpi_awareness()
        try:
            if hasattr(api.user32, "SetThreadDpiAwarenessContext"):
                api.user32.SetThreadDpiAwarenessContext(api.DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)
        except Exception:
            pass
        comtypes.CoInitialize()
        uia_mod: Any = None
        uia: Any = None
        try:
            uia_mod = comtypes.client.GetModule("UIAutomationCore.dll")
            uia = comtypes.CoCreateInstance(
                uia_mod.CUIAutomation._reg_clsid_,
                interface=uia_mod.IUIAutomation,
            )
        except Exception as exc:
            self._init_error = exc
        finally:
            self._ready.set()

        try:
            while True:
                item = self._tasks.get()
                if item is None:
                    break
                fn, fut = item
                if self._init_error is not None:
                    fut.set_exception(
                        UIAError(
                            f"UIA COM initialization failed: {self._init_error}",
                            hint="Verify UIAutomationCore.dll is available on this Windows host.",
                        )
                    )
                    continue
                try:
                    res = fn(uia, uia_mod)
                    fut.set_result(res)
                except Exception as exc:
                    fut.set_exception(exc)
        finally:
            uia = None
            comtypes.CoUninitialize()

    def run(self, fn: Callable[[Any, Any], T], timeout_s: float = 8.0) -> T:
        if not self._thread.is_alive():
            raise UIAError("UIA COM worker thread is not running")
        fut: concurrent.futures.Future[T] = concurrent.futures.Future()
        self._tasks.put((fn, fut))
        try:
            return fut.result(timeout=timeout_s)
        except concurrent.futures.TimeoutError as exc:
            raise UIAError(
                f"UIA COM operation timed out after {timeout_s:.1f}s",
                hint="Target application may be hung or presenting a huge UI tree; scope to a specific window or reduce max_depth.",
            ) from exc

    def close(self) -> None:
        self._tasks.put(None)
        if self._thread.is_alive():
            self._thread.join(timeout=1.5)


def build_cache_request(uia: Any, uia_mod: Any) -> Any:
    """Create a CacheRequest pre-fetching core UI properties and control patterns."""
    cr = uia.CreateCacheRequest()
    for prop_id in (
        UIA_RUNTIME_ID_PROPERTY_ID,
        UIA_BOUNDING_RECTANGLE_PROPERTY_ID,
        UIA_PROCESS_ID_PROPERTY_ID,
        UIA_CONTROL_TYPE_PROPERTY_ID,
        UIA_NAME_PROPERTY_ID,
        UIA_HAS_KEYBOARD_FOCUS_PROPERTY_ID,
        UIA_IS_ENABLED_PROPERTY_ID,
        UIA_AUTOMATION_ID_PROPERTY_ID,
        UIA_CLASS_NAME_PROPERTY_ID,
        UIA_IS_PASSWORD_PROPERTY_ID,
        UIA_NATIVE_WINDOW_HANDLE_PROPERTY_ID,
        UIA_IS_OFFSCREEN_PROPERTY_ID,
        UIA_VALUE_VALUE_PROPERTY_ID,
        UIA_SELECTION_ITEM_IS_SELECTED_PROPERTY_ID,
        UIA_TOGGLE_STATE_PROPERTY_ID,
        UIA_RANGE_VALUE_VALUE_PROPERTY_ID,
    ):
        cr.AddProperty(prop_id)

    for pattern_id in (
        UIA_INVOKE_PATTERN_ID,
        UIA_VALUE_PATTERN_ID,
        UIA_TOGGLE_PATTERN_ID,
        UIA_SELECTION_ITEM_PATTERN_ID,
        UIA_EXPAND_COLLAPSE_PATTERN_ID,
        UIA_SCROLL_PATTERN_ID,
        UIA_RANGE_VALUE_PATTERN_ID,
        UIA_TEXT_PATTERN_ID,
    ):
        try:
            cr.AddPattern(pattern_id)
        except Exception:
            pass

    cr.TreeScope = uia_mod.TreeScope_Element
    cr.TreeFilter = uia.ControlViewCondition
    return cr


_DEFAULT_WORKER: UIAComWorker | None = None
_WORKER_LOCK = threading.Lock()


def get_uia_worker() -> UIAComWorker:
    global _DEFAULT_WORKER
    with _WORKER_LOCK:
        if _DEFAULT_WORKER is None:
            _DEFAULT_WORKER = UIAComWorker()
        return _DEFAULT_WORKER
