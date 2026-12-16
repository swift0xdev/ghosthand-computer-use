"""Post-action verification combining WinEventHook activity, frame diffing, and settle waiting."""

from __future__ import annotations

import time
from dataclasses import dataclass

from PIL import Image

from ghosthand.capture.diff import diff_frames
from ghosthand.capture.engine import CaptureEngine
from ghosthand.types import Rect
from ghosthand.win32.events import WinEventMonitor


@dataclass(frozen=True, slots=True)
class VerificationOutcome:
    changed: bool
    visual_change_ratio: float
    events_observed: int
    settled: bool
    waited_ms: float


class ActionVerifier:
    """Verifies UI mutation and settles animations after mouse/keyboard/UIA actions."""

    def __init__(
        self,
        capture_engine: CaptureEngine,
        event_monitor: WinEventMonitor | None = None,
    ) -> None:
        self._capture = capture_engine
        self._events = event_monitor

    def capture_baseline(self, region: Rect | None = None) -> tuple[Image.Image | None, int]:
        ts = int(time.time() * 1000)
        if region is None or region.is_empty():
            return None, ts
        try:
            img, _ = self._capture.capture_rect(region)
            return img, ts
        except Exception:
            return None, ts

    def wait_for_idle(self, *, idle_ms: int = 200, max_wait_ms: int = 1200) -> tuple[bool, float]:
        t0 = time.perf_counter()
        if self._events is None or not self._events.is_running:
            time.sleep(min(idle_ms, max_wait_ms) / 1000.0)
            return True, round((time.perf_counter() - t0) * 1000.0, 2)

        deadline = t0 + (max_wait_ms / 1000.0)
        quiet_target_s = idle_ms / 1000.0
        while time.perf_counter() < deadline:
            # Prefer structural WinEvent timestamp so video clocks, animations & HUD moves don't stall wait_for_idle
            raw_struct = (
                self._events.latest_structural_timestamp_ms()
                if hasattr(self._events, "latest_structural_timestamp_ms")
                else None
            )
            last_ev_ms = raw_struct if isinstance(raw_struct, int) else self._events.latest_timestamp_ms()
            now_ms = int(time.time() * 1000)
            if last_ev_ms == 0 or (now_ms - last_ev_ms) >= idle_ms:
                return True, round((time.perf_counter() - t0) * 1000.0, 2)
            time.sleep(min(0.02, quiet_target_s))
        return False, round((time.perf_counter() - t0) * 1000.0, 2)

    def verify_after_action(
        self,
        *,
        baseline_image: Image.Image | None,
        baseline_ts_ms: int,
        region: Rect | None,
        idle_wait_ms: int = 70,
        timeout_ms: int = 420,
    ) -> VerificationOutcome:
        t0 = time.perf_counter()
        deadline = t0 + (timeout_ms / 1000.0)
        events_count = 0
        visual_ratio = 0.0
        visual_changed = False

        # Event-driven ultra-fast poll (12ms): exit immediately on first WinEvent or ROI pixel change
        poll_idx = 0
        while time.perf_counter() < deadline:
            if self._events is not None and self._events.is_running:
                events_count = len(self._events.events_since(baseline_ts_ms))
                if events_count > 0:
                    break
            # Check local ROI frame on first pass and every other poll to avoid redundant captures
            if (
                baseline_image is not None
                and region is not None
                and not region.is_empty()
                and (poll_idx % 2 == 0)
            ):
                try:
                    after_img, _ = self._capture.capture_rect(region)
                    diff = diff_frames(baseline_image, after_img)
                    visual_ratio = diff.change_ratio
                    visual_changed = diff.changed
                    if visual_changed:
                        break
                except Exception:
                    pass
            poll_idx += 1
            time.sleep(0.012)

        # Quick crisp settle: if a WinEvent already confirmed UI response, avoid burning long sleeps
        settle_idle = min(idle_wait_ms, 45) if (events_count > 0 or visual_changed) else idle_wait_ms
        settle_cap = min(120, timeout_ms) if (events_count > 0 or visual_changed) else min(180, timeout_ms)
        settled, _ = self.wait_for_idle(idle_ms=settle_idle, max_wait_ms=settle_cap)
        if self._events is not None and self._events.is_running:
            events_count = max(events_count, len(self._events.events_since(baseline_ts_ms)))

        waited_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return VerificationOutcome(
            changed=visual_changed or (events_count > 0),
            visual_change_ratio=visual_ratio,
            events_observed=events_count,
            settled=settled,
            waited_ms=waited_ms,
        )
