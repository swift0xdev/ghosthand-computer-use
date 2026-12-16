"""Versioned UIStateSnapshot ring buffer with stateId minting, staleness checks, and lookup."""

from __future__ import annotations

import threading
import time
from collections import deque

from ghosthand.errors import ElementNotFoundError, StaleStateError
from ghosthand.types import UIElement, UIStateSnapshot


class StateStore:
    """Thread-safe ring buffer of immutable desktop observations keyed by stateId."""

    def __init__(self, max_history: int = 32) -> None:
        self._max_history = max(4, max_history)
        self._history: deque[UIStateSnapshot] = deque(maxlen=self._max_history)
        self._by_id: dict[str, UIStateSnapshot] = {}
        self._seq = 0
        self._lock = threading.Lock()

    def next_state_id(self) -> str:
        with self._lock:
            self._seq += 1
            return f"st_{self._seq:04d}"

    def record(self, snapshot: UIStateSnapshot) -> UIStateSnapshot:
        with self._lock:
            if len(self._history) == self._max_history:
                evicted = self._history.popleft()
                self._by_id.pop(evicted.state_id, None)
            self._history.append(snapshot)
            self._by_id[snapshot.state_id] = snapshot
            return snapshot

    def latest(self) -> UIStateSnapshot | None:
        with self._lock:
            return self._history[-1] if self._history else None

    def get(self, state_id: str) -> UIStateSnapshot | None:
        with self._lock:
            return self._by_id.get(state_id)

    def previous_before(self, state_id: str) -> UIStateSnapshot | None:
        with self._lock:
            items = list(self._history)
            for idx, snap in enumerate(items):
                if snap.state_id == state_id and idx > 0:
                    return items[idx - 1]
            return None

    def validate_state(
        self,
        state_id: str | None,
        *,
        require_latest: bool = False,
        max_age_ms: int = 30000,
    ) -> UIStateSnapshot:
        latest = self.latest()
        if latest is None:
            raise StaleStateError(
                "No desktop observation has been recorded yet",
                hint="Call observe_desktop before referencing a state_id or element_id.",
            )
        if state_id is None:
            return latest
        snap = self.get(state_id)
        if snap is None:
            raise StaleStateError(
                f"Unknown or evicted state_id '{state_id}' (latest is '{latest.state_id}')",
                hint="Call observe_desktop to obtain a fresh state_id.",
            )
        if require_latest and snap.state_id != latest.state_id:
            raise StaleStateError(
                f"Stale state_id '{state_id}'; current state is '{latest.state_id}'",
                hint="Re-read the latest UI state with observe_desktop before acting.",
            )
        age_ms = int(time.time() * 1000) - snap.timestamp_ms
        if age_ms > max_age_ms:
            raise StaleStateError(
                f"state_id '{state_id}' expired ({age_ms}ms old > {max_age_ms}ms)",
                hint="Call observe_desktop to refresh the desktop state.",
            )
        return snap

    def resolve_element(
        self,
        *,
        element_id: str | None = None,
        som_id: int | None = None,
        state_id: str | None = None,
        require_latest: bool = False,
        max_age_ms: int = 30000,
    ) -> tuple[UIStateSnapshot, UIElement]:
        snap = self.validate_state(
            state_id, require_latest=require_latest, max_age_ms=max_age_ms
        )
        for elem in snap.elements:
            if element_id and elem.element_id == element_id:
                return snap, elem
            if som_id is not None and elem.som_id == som_id:
                return snap, elem

        target_desc = f"element_id={element_id}" if element_id else f"som_id={som_id}"
        raise ElementNotFoundError(
            f"Could not find {target_desc} in state '{snap.state_id}'",
            hint="Use search_ui_elements or observe_desktop to inspect current element IDs.",
        )

    def history_ids(self) -> list[str]:
        with self._lock:
            return [s.state_id for s in self._history]
