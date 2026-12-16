"""Typed exception hierarchy for GhostHand Computer Use."""

from __future__ import annotations

from typing import Any


class GhostHandError(Exception):
    """Base error carrying an actionable code and hint for MCP callers."""

    code: str = "ghosthand_error"

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        hint: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code
        self.message = message
        self.hint = hint
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "error": self.code,
            "message": self.message,
        }
        if self.hint:
            payload["hint"] = self.hint
        if self.details:
            payload["details"] = self.details
        return payload


class StaleStateError(GhostHandError):
    code = "stale_state"


class ElementNotFoundError(GhostHandError):
    code = "element_not_found"


class PolicyBlockedError(GhostHandError):
    code = "policy_blocked"


class KillSwitchActiveError(GhostHandError):
    code = "kill_switch_active"


class Win32Error(GhostHandError):
    code = "win32_error"


class UIAError(GhostHandError):
    code = "uia_error"


class CaptureError(GhostHandError):
    code = "capture_error"


class OCRError(GhostHandError):
    code = "ocr_error"


class CDPError(GhostHandError):
    code = "cdp_error"


class InputError(GhostHandError):
    code = "input_error"
