"""Rule-based policy engine: sensitive-app blocklists, immutable baseline sandboxes, launch & shortcut guards."""

from __future__ import annotations

import os
import re
import urllib.parse

from ghosthand.config import PolicyConfig
from ghosthand.errors import PolicyBlockedError
from ghosthand.types import Point, WindowInfo

_DESTRUCTIVE_SHORTCUTS = frozenset(
    {
        "alt+f4",
        "win+l",
        "ctrl+alt+del",
        "win+r",
    }
)

_KEY_ALIASES: dict[str, str] = {
    "lctrl": "ctrl",
    "rctrl": "ctrl",
    "control": "ctrl",
    "lalt": "alt",
    "ralt": "alt",
    "menu": "alt",
    "lshift": "shift",
    "rshift": "shift",
    "lwin": "win",
    "rwin": "win",
    "super": "win",
    "meta": "win",
    "cmd": "win",
    "delete": "del",
}

_ALWAYS_BLOCKED_BINARIES = frozenset(
    {
        "format",
        "diskpart",
        "regedit",
        "bcdedit",
        "cipher",
        "shutdown",
    }
)

_RESTRICTED_INTERPRETERS = frozenset(
    {
        "cmd",
        "powershell",
        "pwsh",
        "wscript",
        "cscript",
        "mshta",
        "rundll32",
        "regsvr32",
        "certutil",
        "bitsadmin",
        "wsl",
        "bash",
    }
)

_MS_SETTINGS_RE = re.compile(r"^ms-settings:[a-z0-9-]+$")
_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:[\\/]")
_URI_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_BROWSER_STEMS = frozenset({"chrome", "msedge", "brave", "firefox"})


def _normalize_chord(chord: str) -> str:
    tokens = {
        _KEY_ALIASES.get(p.strip().lower(), p.strip().lower())
        for p in chord.split("+")
        if p.strip()
    }
    if tokens == {"alt", "f4"}:
        return "alt+f4"
    if tokens == {"win", "l"}:
        return "win+l"
    if tokens == {"ctrl", "alt", "del"}:
        return "ctrl+alt+del"
    if tokens == {"win", "r"}:
        return "win+r"
    return "+".join(sorted(tokens))


def _proc_stem(name: str) -> str:
    base = os.path.basename(name.strip().lower())
    for suffix in (".exe", ".com", ".bat", ".cmd"):
        if base.endswith(suffix):
            return base[: -len(suffix)]
    return base


class PolicyEngine:
    """Enforces process/window allowlists, immutable operator baselines, launch rules, and key guards."""

    def __init__(self, config: PolicyConfig) -> None:
        self._cfg = config
        self._baseline_dry_run: bool = bool(config.dry_run)
        self._baseline_allowed_processes: frozenset[str] = frozenset(
            _proc_stem(p) for p in config.allowed_processes if p.strip()
        )
        self._baseline_allowed_hwnds: frozenset[int] = frozenset(
            int(h) for h in config.allowed_hwnds
        )
        self._baseline_allowed_region: tuple[int, int, int, int] | None = (
            config.allowed_region
        )

    @property
    def config(self) -> PolicyConfig:
        return self._cfg

    def update_scope(
        self,
        *,
        allowed_processes: list[str] | None = None,
        allowed_hwnds: list[int] | None = None,
        allowed_region: tuple[int, int, int, int] | None = None,
        dry_run: bool | None = None,
        from_mcp: bool = False,
    ) -> PolicyConfig:
        if allowed_region is not None:
            rl, rt, rr, rb = allowed_region
            if rl >= rr or rt >= rb:
                raise ValueError("allowed_region requires left < right and top < bottom")

        if from_mcp and not self._cfg.allow_mcp_policy_override:
            if dry_run is False and self._baseline_dry_run:
                raise PolicyBlockedError(
                    "MCP caller cannot disable operator-enforced dry_run mode",
                    hint="Start GhostHand without --dry-run or set allow_mcp_policy_override=true.",
                )
            if allowed_processes is not None and self._baseline_allowed_processes:
                req_procs = {_proc_stem(p) for p in allowed_processes if p.strip()}
                if not req_procs or not req_procs.issubset(self._baseline_allowed_processes):
                    raise PolicyBlockedError(
                        "MCP caller cannot widen or clear operator-enforced allowed_processes scope",
                        hint=f"Baseline allowed processes: {sorted(self._baseline_allowed_processes)}",
                        details={"requested": allowed_processes},
                    )
            if allowed_hwnds is not None and self._baseline_allowed_hwnds:
                req_hwnds = {int(h) for h in allowed_hwnds}
                if not req_hwnds or not req_hwnds.issubset(self._baseline_allowed_hwnds):
                    raise PolicyBlockedError(
                        "MCP caller cannot widen or clear operator-enforced allowed_hwnds scope",
                        hint=f"Baseline allowed HWNDs: {sorted(self._baseline_allowed_hwnds)}",
                    )
            if allowed_region is not None and self._baseline_allowed_region is not None:
                bl, bt, br, bb = self._baseline_allowed_region
                rl, rt, rr, rb = allowed_region
                if rl < bl or rt < bt or rr > br or rb > bb:
                    raise PolicyBlockedError(
                        "MCP caller cannot widen operator-enforced allowed_region",
                        hint=f"Baseline allowed_region: {self._baseline_allowed_region}",
                    )

        if allowed_processes is not None:
            self._cfg.allowed_processes = [p.strip().lower() for p in allowed_processes if p.strip()]
        if allowed_hwnds is not None:
            self._cfg.allowed_hwnds = [int(h) for h in allowed_hwnds]
        if allowed_region is not None:
            self._cfg.allowed_region = allowed_region
        if dry_run is not None:
            self._cfg.dry_run = dry_run
        return self._cfg

    def check_launch_target(self, target: str) -> None:
        cleaned = target.strip()
        if not cleaned or any(ord(c) < 32 for c in cleaned):
            raise PolicyBlockedError("Invalid or empty launch target")

        if cleaned.startswith(("\\\\", "//")):
            raise PolicyBlockedError(
                f"UNC network path '{cleaned}' is blocked by launch policy",
                hint="Only local Windows executables, HTTPS URLs, and ms-settings: pages may be launched.",
            )

        allowed_stems = {_proc_stem(p) for p in self._cfg.allowed_processes if p.strip()}
        low = cleaned.lower()

        if low.startswith(("http://", "https://")):
            parsed = urllib.parse.urlsplit(cleaned)
            if not parsed.netloc or any(c.isspace() for c in cleaned):
                raise PolicyBlockedError(f"Malformed HTTP(S) launch URL '{cleaned}'")
            if allowed_stems and not (allowed_stems & _BROWSER_STEMS):
                raise PolicyBlockedError(
                    "Launching browser URLs is outside allowed_processes scope",
                    details={"allowed_processes": self._cfg.allowed_processes},
                )
            return

        if low.startswith("ms-settings:"):
            if not _MS_SETTINGS_RE.fullmatch(low):
                raise PolicyBlockedError(
                    f"Invalid ms-settings URI '{cleaned}'",
                    hint="Expected format 'ms-settings:<page-slug>' (lowercase letters, digits, hyphens).",
                )
            if allowed_stems and "systemsettings" not in allowed_stems:
                raise PolicyBlockedError(
                    "Launching Windows Settings is outside allowed_processes scope",
                    details={"allowed_processes": self._cfg.allowed_processes},
                )
            return

        if not _WINDOWS_DRIVE_RE.match(cleaned) and _URI_SCHEME_RE.match(cleaned):
            raise PolicyBlockedError(
                f"URI scheme in '{cleaned}' is blocked by launch policy",
                hint="Only http://, https://, and ms-settings: URIs are permitted.",
            )

        stem = _proc_stem(cleaned)
        blocked_stems = {_proc_stem(bp) for bp in self._cfg.blocked_processes if bp.strip()}
        if stem in _ALWAYS_BLOCKED_BINARIES or stem in blocked_stems:
            raise PolicyBlockedError(
                f"Launching restricted utility or process '{cleaned}' is blocked by policy",
                hint="Destructive utilities and credential managers cannot be launched by GhostHand.",
            )

        if stem in _RESTRICTED_INTERPRETERS and stem not in allowed_stems:
            raise PolicyBlockedError(
                f"Launching command/script interpreter '{cleaned}' is blocked by default policy",
                hint="Add the interpreter explicitly to allowed_processes if shell launching is intended.",
            )

        if allowed_stems and stem not in allowed_stems:
            raise PolicyBlockedError(
                f"Target '{cleaned}' is outside allowed_processes scope",
                hint=f"Allowed processes: {self._cfg.allowed_processes}",
                details={"target": cleaned, "allowed_processes": self._cfg.allowed_processes},
            )

    def check_window(self, win: WindowInfo | None, *, action: str) -> None:
        if win is None:
            return
        proc = win.process_name.lower().strip()
        proc_base = _proc_stem(proc)
        title = win.title.lower()

        for blocked_proc in self._cfg.blocked_processes:
            bp = blocked_proc.lower().strip()
            if bp and (proc == bp or proc_base == _proc_stem(bp)):
                raise PolicyBlockedError(
                    f"Action '{action}' blocked on sensitive process '{win.process_name}'",
                    hint="Password managers, UAC prompts, and credential dialogs are protected by policy.",
                    details={"process": win.process_name, "hwnd": win.hwnd},
                )

        for kw in self._cfg.blocked_title_keywords:
            if kw.lower() in title:
                raise PolicyBlockedError(
                    f"Action '{action}' blocked on sensitive window '{win.title}'",
                    hint="Window title matches a protected security/credential keyword.",
                    details={"title": win.title, "hwnd": win.hwnd},
                )

        if self._cfg.allowed_hwnds and win.hwnd not in self._cfg.allowed_hwnds:
            raise PolicyBlockedError(
                f"Window {win.hwnd} ('{win.title}') is outside allowed_hwnds scope",
                hint=f"Call set_policy_scope or focus one of {self._cfg.allowed_hwnds}.",
                details={"hwnd": win.hwnd, "allowed_hwnds": self._cfg.allowed_hwnds},
            )

        if self._cfg.allowed_processes:
            allowed_norm = {_proc_stem(p) for p in self._cfg.allowed_processes if p.strip()}
            if proc not in allowed_norm and proc_base not in allowed_norm:
                raise PolicyBlockedError(
                    f"Process '{win.process_name}' is outside allowed_processes scope",
                    hint=f"Allowed processes: {self._cfg.allowed_processes}",
                    details={"process": win.process_name, "allowed_processes": self._cfg.allowed_processes},
                )

    def check_point(self, point: Point, *, action: str) -> None:
        if self._cfg.allowed_region is None:
            return
        left, top, right, bottom = self._cfg.allowed_region
        if not (left <= point.x < right and top <= point.y < bottom):
            raise PolicyBlockedError(
                f"Point ({point.x}, {point.y}) for '{action}' is outside allowed_region ({left},{top},{right},{bottom})",
                hint="Update allowed_region via set_policy_scope or target coordinates inside the permitted region.",
            )

    def check_shortcut(self, chord: str) -> None:
        if not self._cfg.block_destructive_shortcuts:
            return
        norm = _normalize_chord(chord)
        if norm in _DESTRUCTIVE_SHORTCUTS:
            raise PolicyBlockedError(
                f"Key chord '{chord}' is blocked by destructive-shortcut policy",
                hint="Disable block_destructive_shortcuts in config if explicitly required.",
                details={"chord": chord},
            )
