"""Built-in Windows Native App Drivers (VS Code, Browser, Terminal, Explorer, Settings)."""

from __future__ import annotations

from ghosthand.apps.base import AppDriver, AppDriverRegistry
from ghosthand.apps.browser import BrowserDriver
from ghosthand.apps.explorer import ExplorerDriver
from ghosthand.apps.settings import COMMON_SETTINGS_PAGES, SettingsDriver
from ghosthand.apps.terminal import TerminalDriver
from ghosthand.apps.vscode import VSCodeDriver


def create_default_registry() -> AppDriverRegistry:
    reg = AppDriverRegistry()
    reg.register(VSCodeDriver())
    reg.register(BrowserDriver())
    reg.register(TerminalDriver())
    reg.register(ExplorerDriver())
    reg.register(SettingsDriver())
    return reg


__all__ = [
    "AppDriver",
    "AppDriverRegistry",
    "BrowserDriver",
    "COMMON_SETTINGS_PAGES",
    "ExplorerDriver",
    "SettingsDriver",
    "TerminalDriver",
    "VSCodeDriver",
    "create_default_registry",
]
