"""Native Windows global cursor hiding (no double cursors) and HumanInputShield (blocks accidental user clicks/keys except STOP)."""

from __future__ import annotations

import atexit
from collections.abc import Callable
import ctypes
import threading
import time
from typing import Literal

from ghosthand.types import Rect
from ghosthand.win32 import api
from ghosthand.win32.dpi import get_current_desktop_name

_CURSOR_LOCK = threading.Lock()
_CURSOR_HIDDEN_GLOBAL = False

_BLOCKED_MOUSE_MSGS = frozenset(
    {
        api.WM_LBUTTONDOWN,
        api.WM_LBUTTONUP,
        api.WM_RBUTTONDOWN,
        api.WM_RBUTTONUP,
        api.WM_MBUTTONDOWN,
        api.WM_MBUTTONUP,
        api.WM_XBUTTONDOWN,
        api.WM_XBUTTONUP,
        api.WM_MOUSEWHEEL,
        api.WM_MOUSEHWHEEL,
    }
)
_FEEDBACK_MOUSE_MSGS = frozenset(
    {
        api.WM_LBUTTONDOWN,
        api.WM_RBUTTONDOWN,
        api.WM_MBUTTONDOWN,
        api.WM_XBUTTONDOWN,
        api.WM_MOUSEWHEEL,
        api.WM_MOUSEHWHEEL,
    }
)
_MODIFIER_VKS = frozenset({0x10, 0x11, 0x12, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0x5B, 0x5C})
_VK_ESCAPE = 0x1B
_VK_K = 0x4B


def restore_system_cursors(*, force: bool = False) -> bool:
    """Atomically restore all standard Windows cursors from the user's active OS cursor scheme."""
    global _CURSOR_HIDDEN_GLOBAL
    with _CURSOR_LOCK:
        if not force and not _CURSOR_HIDDEN_GLOBAL:
            return True
        ok = bool(api.user32.SystemParametersInfoW(api.SPI_SETCURSORS, 0, None, 0))
        _CURSOR_HIDDEN_GLOBAL = False
        return ok


atexit.register(restore_system_cursors)


class SystemCursorHider:
    """Replaces standard Windows system cursors with a transparent 32x32 blank cursor while GhostHand draws its own."""

    def __init__(self, *, skip_headless: bool = True) -> None:
        self._skip_headless = skip_headless

    @property
    def is_hidden(self) -> bool:
        with _CURSOR_LOCK:
            return _CURSOR_HIDDEN_GLOBAL

    def hide(self) -> bool:
        global _CURSOR_HIDDEN_GLOBAL
        if self._skip_headless and get_current_desktop_name().lower() != "default":
            return False
        with _CURSOR_LOCK:
            if _CURSOR_HIDDEN_GLOBAL:
                return True
            hinst = int(api.kernel32.GetModuleHandleW(None) or 0)
            # 32x32 monochrome cursor: AND=0xFF (screen), XOR=0x00 (no invert) -> 100% invisible
            and_mask = (ctypes.c_ubyte * 128)(*([0xFF] * 128))
            xor_mask = (ctypes.c_ubyte * 128)(*([0x00] * 128))
            replaced_any = False
            for cid in api.SYSTEM_CURSOR_IDS:
                hcur = api.user32.CreateCursor(hinst, 0, 0, 32, 32, and_mask, xor_mask)
                if not hcur:
                    continue
                if api.user32.SetSystemCursor(hcur, cid):
                    replaced_any = True
                else:
                    api.user32.DestroyCursor(hcur)
            if replaced_any:
                _CURSOR_HIDDEN_GLOBAL = True
            return replaced_any

    def restore(self) -> bool:
        return restore_system_cursors(force=False)


HookDecision = Literal["allow", "block", "stop", "block_feedback"]


def evaluate_mouse_hook_event(
    *,
    msg: int,
    x: int,
    y: int,
    flags: int,
    extra_info: int,
    stop_rect: Rect | None,
    agent_moving: bool,
) -> tuple[HookDecision, bool]:
    """Pure decision engine for WH_MOUSE_LL events. Returns (decision, is_hovering_stop)."""
    # Always allow GhostHand's own SendInput events through at zero latency
    if extra_info == api.GHOSTHAND_INPUT_TAG or (flags & api.LLMHF_INJECTED):
        return "allow", False

    in_stop = False
    if stop_rect is not None and not stop_rect.is_empty():
        pad = 6
        in_stop = (
            (stop_rect.left - pad) <= x <= (stop_rect.right + pad)
            and (stop_rect.top - pad) <= y <= (stop_rect.bottom + pad)
        )

    if msg == api.WM_MOUSEMOVE:
        # Block physical mouse jitter while GhostHand is mid-glide; allow gliding to STOP otherwise
        return ("block" if agent_moving else "allow"), in_stop

    if msg == api.WM_LBUTTONDOWN and in_stop:
        return "stop", True

    if msg == api.WM_LBUTTONUP and in_stop:
        return "block", True

    if msg in _FEEDBACK_MOUSE_MSGS:
        return "block_feedback", in_stop

    if msg in _BLOCKED_MOUSE_MSGS:
        return "block", in_stop

    return "allow", in_stop


def evaluate_keyboard_hook_event(
    *,
    msg: int,
    vk_code: int,
    flags: int,
    extra_info: int,
    ctrl_down: bool,
    alt_down: bool,
    shift_down: bool,
    now: float,
    last_esc_ts: float,
) -> tuple[HookDecision, float]:
    """Pure decision engine for WH_KEYBOARD_LL events. Returns (decision, updated_last_esc_ts)."""
    if extra_info == api.GHOSTHAND_INPUT_TAG or (flags & api.LLKHF_INJECTED):
        return "allow", last_esc_ts

    is_down = msg in (api.WM_KEYDOWN, api.WM_SYSKEYDOWN)
    is_up = msg in (api.WM_KEYUP, api.WM_SYSKEYUP)

    # Always let modifier key-ups through so OS modifier state never sticks
    if is_up and vk_code in _MODIFIER_VKS:
        return "allow", last_esc_ts

    if is_down:
        # Emergency Escape 1: Ctrl+Alt+Shift+K
        if vk_code == _VK_K and ctrl_down and alt_down and shift_down:
            return "stop", last_esc_ts
        # Emergency Escape 2: Double-tap Esc within 0.55s
        if vk_code == _VK_ESCAPE:
            if (now - last_esc_ts) <= 0.55:
                return "stop", 0.0
            return "block_feedback", now
        return "block_feedback", last_esc_ts

    return "block", last_esc_ts


class HumanInputShield:
    """Blocks physical human clicks, scrolls, and keystrokes while GhostHand works, keeping STOP button & Esc×2 live."""

    def __init__(
        self,
        *,
        on_stop: Callable[[str], None] | None = None,
        on_blocked_input: Callable[[str], None] | None = None,
        skip_headless: bool = True,
    ) -> None:
        self._on_stop = on_stop
        self._on_blocked_input = on_blocked_input
        self._skip_headless = skip_headless

        self._stop_rect: Rect | None = None
        self._agent_moving: bool = False
        self._stop_hovered: bool = False
        self._last_esc_ts: float = 0.0
        self._last_feedback_ts: float = 0.0
        self._stop_fired: bool = False

        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._stop_ev = threading.Event()
        self._started_ok = False
        self._mouse_cb_ref: object | None = None
        self._kb_cb_ref: object | None = None

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and self._started_ok

    @property
    def is_stop_hovered(self) -> bool:
        return self._stop_hovered

    def set_stop_rect(self, rect: Rect | None) -> None:
        self._stop_rect = rect

    def set_agent_moving(self, moving: bool) -> None:
        self._agent_moving = bool(moving)

    def _fire_stop(self, reason: str) -> None:
        if self._stop_fired:
            return
        self._stop_fired = True
        self._stop_ev.set()
        cb = self._on_stop
        if cb is not None:
            threading.Thread(target=cb, args=(reason,), name="ghosthand-stop-dispatch", daemon=True).start()

    def _fire_blocked(self, hint: str) -> None:
        now = time.perf_counter()
        if (now - self._last_feedback_ts) < 0.25:
            return
        self._last_feedback_ts = now
        cb = self._on_blocked_input
        if cb is not None:
            threading.Thread(target=cb, args=(hint,), name="ghosthand-block-hint", daemon=True).start()

    def start(self, timeout_s: float = 1.0) -> bool:
        if self.is_running:
            return True
        if self._skip_headless and get_current_desktop_name().lower() != "default":
            return False
        self._stop_ev.clear()
        self._ready.clear()
        self._started_ok = False
        self._stop_fired = False
        self._stop_hovered = False
        self._last_esc_ts = 0.0
        self._thread = threading.Thread(target=self._run_loop, name="ghosthand-input-shield", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=timeout_s)
        return self._started_ok

    def stop(self) -> None:
        self._stop_ev.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.2)
        self._thread = None
        self._started_ok = False
        self._stop_hovered = False

    def _run_loop(self) -> None:
        def _mouse_proc(n_code: int, w_param: int, l_param: int) -> int:
            if n_code >= 0 and l_param:
                info = ctypes.cast(l_param, ctypes.POINTER(api.MSLLHOOKSTRUCT)).contents
                decision, hovered = evaluate_mouse_hook_event(
                    msg=int(w_param),
                    x=int(info.pt.x),
                    y=int(info.pt.y),
                    flags=int(info.flags),
                    extra_info=int(info.dwExtraInfo),
                    stop_rect=self._stop_rect,
                    agent_moving=self._agent_moving,
                )
                self._stop_hovered = hovered
                if decision == "stop":
                    self._fire_stop("Stopped by user via GhostHand HUD STOP button")
                    return 1
                if decision == "block_feedback":
                    self._fire_blocked("Input Locked  •  Click STOP")
                    return 1
                if decision == "block":
                    return 1
            return int(api.user32.CallNextHookEx(None, n_code, w_param, l_param))

        def _kb_proc(n_code: int, w_param: int, l_param: int) -> int:
            if n_code >= 0 and l_param:
                info = ctypes.cast(l_param, ctypes.POINTER(api.KBDLLHOOKSTRUCT)).contents
                ctrl = bool(api.user32.GetAsyncKeyState(0x11) & 0x8000)
                alt = bool(api.user32.GetAsyncKeyState(0x12) & 0x8000)
                shift = bool(api.user32.GetAsyncKeyState(0x10) & 0x8000)
                decision, new_esc = evaluate_keyboard_hook_event(
                    msg=int(w_param),
                    vk_code=int(info.vkCode),
                    flags=int(info.flags),
                    extra_info=int(info.dwExtraInfo),
                    ctrl_down=ctrl,
                    alt_down=alt,
                    shift_down=shift,
                    now=time.perf_counter(),
                    last_esc_ts=self._last_esc_ts,
                )
                self._last_esc_ts = new_esc
                if decision == "stop":
                    self._fire_stop("Stopped by user emergency keyboard abort")
                    return 1
                if decision == "block_feedback":
                    hint = "Press Esc again or click STOP" if int(info.vkCode) == _VK_ESCAPE else "Input Locked  •  Click STOP"
                    self._fire_blocked(hint)
                    return 1
                if decision == "block":
                    return 1
            return int(api.user32.CallNextHookEx(None, n_code, w_param, l_param))

        mouse_cb = api.HOOKPROC(_mouse_proc)
        kb_cb = api.HOOKPROC(_kb_proc)
        self._mouse_cb_ref = mouse_cb
        self._kb_cb_ref = kb_cb

        h_mouse = api.user32.SetWindowsHookExW(api.WH_MOUSE_LL, mouse_cb, None, 0)
        h_kb = api.user32.SetWindowsHookExW(api.WH_KEYBOARD_LL, kb_cb, None, 0)
        self._started_ok = bool(h_mouse or h_kb)
        self._ready.set()

        if not self._started_ok:
            return

        msg = api.MSG()
        try:
            while not self._stop_ev.is_set():
                while api.user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, api.PM_REMOVE):
                    api.user32.TranslateMessage(ctypes.byref(msg))
                    api.user32.DispatchMessageW(ctypes.byref(msg))
                time.sleep(0.004)
        finally:
            if h_mouse:
                api.user32.UnhookWindowsHookEx(h_mouse)
            if h_kb:
                api.user32.UnhookWindowsHookEx(h_kb)
            self._mouse_cb_ref = None
            self._kb_cb_ref = None
            self._started_ok = False
