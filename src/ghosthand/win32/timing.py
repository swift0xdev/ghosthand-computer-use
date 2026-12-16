"""Sub-millisecond frame pacing helpers (1 ms system timer + hybrid sleep/spin) for silky input & overlay motion."""

from __future__ import annotations

import atexit
import ctypes
import threading
import time

_LOCK = threading.Lock()
_PERIOD_ACTIVE = False


def _end_period() -> None:
    global _PERIOD_ACTIVE
    if _PERIOD_ACTIVE:
        try:
            ctypes.windll.winmm.timeEndPeriod(1)
        except Exception:
            pass
        _PERIOD_ACTIVE = False


def ensure_fine_timer() -> bool:
    """Request 1 ms Windows timer resolution once per process (idempotent, safe on Windows 10 & 11)."""
    global _PERIOD_ACTIVE
    with _LOCK:
        if _PERIOD_ACTIVE:
            return True
        try:
            if ctypes.windll.winmm.timeBeginPeriod(1) == 0:
                _PERIOD_ACTIVE = True
                atexit.register(_end_period)
        except Exception:
            _PERIOD_ACTIVE = False
        return _PERIOD_ACTIVE


def sleep_until(deadline: float, *, spin_s: float = 0.0016) -> None:
    """Sleep until perf_counter() >= deadline with ~0.1 ms accuracy (coarse sleep, then short spin)."""
    ensure_fine_timer()
    while True:
        rem = deadline - time.perf_counter()
        if rem <= 0.0:
            return
        if rem > spin_s + 0.0008:
            time.sleep(rem - spin_s)
        else:
            # Short busy-wait tail; yields the GIL every iteration via sleep(0)
            time.sleep(0)
