"""Declarative workflow macro runner with wait_for_element, assertions, and policy guards."""

from __future__ import annotations

import time
from typing import Any, Literal

from pydantic import BaseModel, Field

from ghosthand.errors import ElementNotFoundError, GhostHandError
from ghosthand.types import UIElement
from ghosthand.uia.patterns import execute_element_pattern
from ghosthand.uia.search import find_matching_elements
from ghosthand.win32.windows import focus_window as win_focus_window, get_foreground_window_info, get_window_info


class WorkflowStep(BaseModel):
    action: Literal[
        "observe",
        "focus_window",
        "wait_for_window",
        "wait_for_element",
        "assert_element",
        "click",
        "type_text",
        "press_keys",
        "wait_for_idle",
    ]
    hwnd: int | None = None
    title_contains: str | None = None
    process_name: str | None = None
    query: str | None = None
    control_type: str | None = None
    automation_id: str | None = None
    text: str | None = None
    keys: str | None = None
    press_enter: bool = False
    timeout_ms: int = Field(default=3000, ge=100, le=30000)
    poll_interval_ms: int = Field(default=150, ge=25, le=2000)


class WorkflowStepResult(BaseModel):
    step_index: int
    action: str
    ok: bool
    elapsed_ms: float
    state_id: str | None = None
    matched_element_id: str | None = None
    message: str = ""


class WorkflowRunResult(BaseModel):
    ok: bool
    total_steps: int
    completed_steps: int
    elapsed_ms: float
    last_state_id: str | None = None
    steps: list[WorkflowStepResult] = Field(default_factory=list)
    error: str | None = None


class WorkflowEngine:
    """Executes deterministic multi-step UI automation macros with safety and state checks."""

    def __init__(self, runtime: Any) -> None:
        self._rt = runtime

    def wait_for_element(
        self,
        *,
        query: str | None = None,
        control_type: str | None = None,
        automation_id: str | None = None,
        hwnd: int | None = None,
        timeout_ms: int = 3000,
        poll_interval_ms: int = 150,
    ) -> tuple[str, UIElement]:
        deadline = time.perf_counter() + (timeout_ms / 1000.0)
        last_state_id: str | None = None
        while True:
            self._rt.killswitch.assert_clear()
            snap = self._rt.observer.observe(
                hwnd=hwnd,
                include_screenshot=False,
                include_ocr=False,
                include_cdp=False,
            )
            last_state_id = snap.state_id
            matches = find_matching_elements(
                snap.elements,
                query=query,
                control_type=control_type,
                automation_id=automation_id,
                limit=3,
            )
            if matches:
                return snap.state_id, matches[0][1]
            if time.perf_counter() >= deadline:
                raise ElementNotFoundError(
                    f"Timed out after {timeout_ms}ms waiting for element (query={query!r}, type={control_type!r}, aid={automation_id!r})",
                    hint="Inspect UI with observe_desktop or widen query/timeout_ms.",
                    details={"last_state_id": last_state_id},
                )
            time.sleep(poll_interval_ms / 1000.0)

    def run(self, steps: list[WorkflowStep]) -> WorkflowRunResult:
        t0 = time.perf_counter()
        results: list[WorkflowStepResult] = []
        last_state_id: str | None = None

        for idx, step in enumerate(steps):
            st0 = time.perf_counter()
            try:
                self._rt.killswitch.assert_clear()
                sid, eid, msg = self._execute_step(step)
                if sid:
                    last_state_id = sid
                results.append(
                    WorkflowStepResult(
                        step_index=idx,
                        action=step.action,
                        ok=True,
                        elapsed_ms=round((time.perf_counter() - st0) * 1000.0, 2),
                        state_id=sid or last_state_id,
                        matched_element_id=eid,
                        message=msg,
                    )
                )
            except Exception as exc:
                err_msg = exc.message if isinstance(exc, GhostHandError) else str(exc)
                results.append(
                    WorkflowStepResult(
                        step_index=idx,
                        action=step.action,
                        ok=False,
                        elapsed_ms=round((time.perf_counter() - st0) * 1000.0, 2),
                        state_id=last_state_id,
                        message=err_msg,
                    )
                )
                return WorkflowRunResult(
                    ok=False,
                    total_steps=len(steps),
                    completed_steps=idx,
                    elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                    last_state_id=last_state_id,
                    steps=results,
                    error=err_msg,
                )

        return WorkflowRunResult(
            ok=True,
            total_steps=len(steps),
            completed_steps=len(steps),
            elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            last_state_id=last_state_id,
            steps=results,
        )

    def _execute_step(self, step: WorkflowStep) -> tuple[str | None, str | None, str]:
        if step.action == "observe":
            snap = self._rt.observer.observe(hwnd=step.hwnd, include_screenshot=False)
            return snap.state_id, None, f"Observed {len(snap.elements)} elements"

        if step.action == "focus_window":
            if step.hwnd is None:
                raise GhostHandError("focus_window step requires hwnd", code="invalid_step")
            self._rt.policy.check_window(get_window_info(step.hwnd), action="workflow.focus_window")
            if not self._rt.config.policy.dry_run:
                win_focus_window(step.hwnd)
                if hasattr(self._rt.observer, "invalidate_uia_cache"):
                    self._rt.observer.invalidate_uia_cache()
            return None, None, f"Focused hwnd={step.hwnd}"

        if step.action == "wait_for_window":
            from ghosthand.win32.windows import find_windows

            deadline = time.perf_counter() + (step.timeout_ms / 1000.0)
            while True:
                self._rt.killswitch.assert_clear()
                wins = find_windows(
                    hwnd=step.hwnd,
                    title_contains=step.title_contains,
                    process_name=step.process_name,
                )
                if wins:
                    return None, None, f"Matched window '{wins[0].title}' ({wins[0].hwnd})"
                if time.perf_counter() >= deadline:
                    raise GhostHandError(
                        f"Timed out waiting for window (title={step.title_contains!r}, proc={step.process_name!r})",
                        code="window_timeout",
                    )
                time.sleep(step.poll_interval_ms / 1000.0)

        if step.action in ("wait_for_element", "assert_element"):
            timeout = step.timeout_ms if step.action == "wait_for_element" else 100
            sid, elem = self.wait_for_element(
                query=step.query,
                control_type=step.control_type,
                automation_id=step.automation_id,
                hwnd=step.hwnd,
                timeout_ms=timeout,
                poll_interval_ms=step.poll_interval_ms,
            )
            return sid, elem.element_id, f"Found {elem.control_type} '{elem.name}'"

        if step.action == "click":
            sid, elem = self.wait_for_element(
                query=step.query,
                control_type=step.control_type,
                automation_id=step.automation_id,
                hwnd=step.hwnd,
                timeout_ms=step.timeout_ms,
                poll_interval_ms=step.poll_interval_ms,
            )
            if elem.hwnd:
                self._rt.policy.check_window(get_window_info(elem.hwnd), action="workflow.click")
            self._rt.policy.check_point(elem.center, action="workflow.click")
            if not self._rt.config.policy.dry_run:
                with self._rt.input_lock.acquire("workflow.click"):
                    used_uia = False
                    if elem.control_type not in ("Edit", "ComboBox", "Document"):
                        try:
                            used_uia, _ = execute_element_pattern(elem, "invoke")
                        except Exception:
                            used_uia = False
                    if not used_uia:
                        self._rt.mouse.click(
                            elem.center.x,
                            elem.center.y,
                            smooth=self._rt.config.input.smooth_mouse,
                            duration_ms=self._rt.config.input.mouse_duration_ms,
                        )
                if hasattr(self._rt.observer, "invalidate_uia_cache"):
                    self._rt.observer.invalidate_uia_cache()
            return sid, elem.element_id, f"Clicked {elem.element_id}"

        if step.action == "type_text":
            self._rt.policy.check_window(get_foreground_window_info(), action="workflow.type_text")
            if not self._rt.config.policy.dry_run and step.text is not None:
                with self._rt.input_lock.acquire("workflow.type_text"):
                    self._rt.keyboard.type_text(step.text, press_enter=step.press_enter)
                if hasattr(self._rt.observer, "invalidate_uia_cache"):
                    self._rt.observer.invalidate_uia_cache()
            return None, None, f"Typed {len(step.text or '')} chars"

        if step.action == "press_keys":
            if not step.keys:
                raise GhostHandError("press_keys step requires keys", code="invalid_step")
            self._rt.policy.check_window(get_foreground_window_info(), action="workflow.press_keys")
            self._rt.policy.check_shortcut(step.keys)
            if not self._rt.config.policy.dry_run:
                with self._rt.input_lock.acquire("workflow.press_keys"):
                    if "+" in step.keys:
                        self._rt.keyboard.press_chord(step.keys)
                    else:
                        self._rt.keyboard.press_key(step.keys)
                if hasattr(self._rt.observer, "invalidate_uia_cache"):
                    self._rt.observer.invalidate_uia_cache()
            return None, None, f"Pressed {step.keys}"

        if step.action == "wait_for_idle":
            settled, waited = self._rt.verifier.wait_for_idle(max_wait_ms=step.timeout_ms)
            return None, None, f"Idle settled={settled} ({waited:.1f}ms)"

        raise GhostHandError(f"Unsupported workflow action: {step.action}", code="invalid_step")
