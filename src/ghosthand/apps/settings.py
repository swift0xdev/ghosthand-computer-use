"""Windows Settings (ms-settings: URI) native driver."""

from __future__ import annotations

import os
import time
from typing import Any

from ghosthand.apps.base import AppDriver
from ghosthand.errors import GhostHandError
from ghosthand.types import ActionResult

COMMON_SETTINGS_PAGES: dict[str, str] = {
    "display": "ms-settings:display",
    "sound": "ms-settings:sound",
    "network": "ms-settings:network-status",
    "wifi": "ms-settings:network-wifi",
    "bluetooth": "ms-settings:bluetooth",
    "apps": "ms-settings:appsfeatures",
    "default_apps": "ms-settings:defaultapps",
    "windows_update": "ms-settings:windowsupdate",
    "privacy": "ms-settings:privacy",
    "developer": "ms-settings:developers",
    "about": "ms-settings:about",
}


class SettingsDriver(AppDriver):
    app_id = "settings"
    process_hints = ("systemsettings.exe",)
    supported_actions = ("open_page", "list_common_pages")

    def execute(self, action: str, params: dict[str, Any], runtime: Any) -> ActionResult:
        t0 = time.perf_counter()
        dry = runtime.config.policy.dry_run

        if action == "list_common_pages":
            return ActionResult(
                ok=True,
                action="app.settings.list_common_pages",
                method="app_driver.settings",
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                message=f"{len(COMMON_SETTINGS_PAGES)} settings pages available",
                details={"pages": COMMON_SETTINGS_PAGES},
            )

        if action == "open_page":
            page = str(params.get("page") or "display").strip().lower()
            uri = COMMON_SETTINGS_PAGES.get(
                page, page if page.startswith("ms-settings:") else f"ms-settings:{page}"
            )
            runtime.policy.check_launch_target(uri)
            if not dry:
                os.startfile(uri)
            return ActionResult(
                ok=True,
                action="app.settings.open_page",
                method="dry_run" if dry else "win32.ShellExecute",
                verified_change=not dry,
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                message=f"Opened {uri}",
                details={"uri": uri},
            )

        raise GhostHandError(f"Unsupported settings action: {action}", code="unsupported_action")
