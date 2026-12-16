"""COM IVirtualDesktopManager integration for Windows virtual desktop inspection."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import threading
from typing import Any

import comtypes
from comtypes import GUID, HRESULT, COMMETHOD, IUnknown

from ghosthand.win32 import api

CLSID_VIRTUAL_DESKTOP_MANAGER = GUID("{AA509086-5CA9-4C25-8F95-589D3C07B48A}")
IID_IVIRTUAL_DESKTOP_MANAGER = GUID("{A5CD92FF-29BE-454C-8D04-D82879FB3F1B}")


class IVirtualDesktopManager(IUnknown):
    _iid_ = IID_IVIRTUAL_DESKTOP_MANAGER
    _methods_ = [
        COMMETHOD(
            [],
            HRESULT,
            "IsWindowOnCurrentVirtualDesktop",
            (["in"], wintypes.HWND, "topLevelWindow"),
            (["out"], ctypes.POINTER(wintypes.BOOL), "onCurrentDesktop"),
        ),
        COMMETHOD(
            [],
            HRESULT,
            "GetWindowDesktopId",
            (["in"], wintypes.HWND, "topLevelWindow"),
            (["out"], ctypes.POINTER(GUID), "desktopId"),
        ),
        COMMETHOD(
            [],
            HRESULT,
            "MoveWindowToDesktop",
            (["in"], wintypes.HWND, "topLevelWindow"),
            (["in"], ctypes.POINTER(GUID), "desktopId"),
        ),
    ]


class VirtualDesktopBridge:
    """Thread-cached safe wrapper over Windows IVirtualDesktopManager COM interface."""

    def __init__(self) -> None:
        self._available: bool | None = None
        self._tls = threading.local()

    def _get_instance(self) -> Any:
        cached = getattr(self._tls, "manager", None)
        if cached is not None:
            return cached
        if getattr(self._tls, "failed", False):
            return None
        try:
            comtypes.CoInitialize()
        except Exception:
            pass
        try:
            obj = comtypes.CoCreateInstance(
                CLSID_VIRTUAL_DESKTOP_MANAGER,
                interface=IVirtualDesktopManager,
            )
            self._tls.manager = obj
            self._available = True
            return obj
        except Exception:
            self._tls.failed = True
            self._available = False
            return None

    def is_available(self) -> bool:
        if self._available is not None:
            return self._available
        return self._get_instance() is not None

    def is_window_on_current_desktop(self, hwnd: int) -> bool:
        mgr = self._get_instance()
        if mgr is None or not api.user32.IsWindow(hwnd):
            return True
        try:
            return bool(mgr.IsWindowOnCurrentVirtualDesktop(hwnd))
        except Exception:
            return True

    def get_window_desktop_id(self, hwnd: int) -> str | None:
        mgr = self._get_instance()
        if mgr is None or not api.user32.IsWindow(hwnd):
            return None
        try:
            guid = mgr.GetWindowDesktopId(hwnd)
            return str(guid)
        except Exception:
            return None

    def move_window_to_desktop(self, hwnd: int, desktop_guid: str) -> bool:
        mgr = self._get_instance()
        if mgr is None or not api.user32.IsWindow(hwnd):
            return False
        try:
            guid = GUID(desktop_guid)
            mgr.MoveWindowToDesktop(hwnd, ctypes.byref(guid))
            return True
        except Exception:
            return False
