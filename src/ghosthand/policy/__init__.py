"""Safety, scoping, atomic input locking, visual redaction, and global kill-switch controls."""

from __future__ import annotations

from ghosthand.policy.guardian import HumanTakeoverError, HumanTakeoverGuardian
from ghosthand.policy.input_lock import InputLock
from ghosthand.policy.killswitch import KillSwitch
from ghosthand.policy.presets import (
    POLICY_PRESETS,
    PolicyPresetSpec,
    apply_policy_preset,
    get_policy_preset,
    list_policy_presets,
)
from ghosthand.policy.redactor import (
    is_sensitive_element,
    redact_sensitive_regions,
    scrub_dict,
    scrub_secrets,
)
from ghosthand.policy.rules import PolicyEngine

__all__ = [
    "HumanTakeoverError",
    "HumanTakeoverGuardian",
    "InputLock",
    "KillSwitch",
    "POLICY_PRESETS",
    "PolicyEngine",
    "PolicyPresetSpec",
    "apply_policy_preset",
    "get_policy_preset",
    "is_sensitive_element",
    "list_policy_presets",
    "redact_sensitive_regions",
    "scrub_dict",
    "scrub_secrets",
]
