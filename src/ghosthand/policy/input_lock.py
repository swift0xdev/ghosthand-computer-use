"""Atomic input mutex preventing concurrent GUI actuation race conditions."""

from __future__ import annotations

import contextlib
import threading
from collections.abc import Iterator

from ghosthand.errors import InputError


class InputLock:
    """Exclusive non-reentrant lock guarding physical Win32 SendInput sequences."""

    def __init__(self, timeout_s: float = 5.0) -> None:
        self._lock = threading.Lock()
        self._timeout_s = timeout_s
        self._holder: str | None = None

    @property
    def current_holder(self) -> str | None:
        return self._holder

    @contextlib.contextmanager
    def acquire(self, owner: str) -> Iterator[None]:
        ok = self._lock.acquire(timeout=self._timeout_s)
        if not ok:
            raise InputError(
                f"Timed out waiting for desktop input lock (held by '{self._holder}')",
                hint="Wait for the active GUI action to finish before issuing another.",
            )
        self._holder = owner
        try:
            yield
        finally:
            self._holder = None
            self._lock.release()
