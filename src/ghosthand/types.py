"""Immutable Pydantic data models shared across GhostHand subsystems."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class FrozenModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class CoordinateSpace(StrEnum):
    PHYSICAL = "physical"
    LOGICAL = "logical"
    NORMALIZED = "normalized"


class Rect(FrozenModel):
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return max(0, self.right - self.left)

    @property
    def height(self) -> int:
        return max(0, self.bottom - self.top)

    @property
    def center_x(self) -> int:
        return self.left + self.width // 2

    @property
    def center_y(self) -> int:
        return self.top + self.height // 2

    @property
    def area(self) -> int:
        return self.width * self.height

    def is_empty(self) -> bool:
        return self.width <= 0 or self.height <= 0

    def contains(self, x: int, y: int) -> bool:
        return self.left <= x < self.right and self.top <= y < self.bottom

    def intersection(self, other: Rect) -> Rect | None:
        left = max(self.left, other.left)
        top = max(self.top, other.top)
        right = min(self.right, other.right)
        bottom = min(self.bottom, other.bottom)
        if right <= left or bottom <= top:
            return None
        return Rect(left=left, top=top, right=right, bottom=bottom)

    def iou(self, other: Rect) -> float:
        inter = self.intersection(other)
        if inter is None:
            return 0.0
        union = self.area + other.area - inter.area
        return inter.area / union if union > 0 else 0.0


class Point(FrozenModel):
    x: int
    y: int


class NormalizedPoint(FrozenModel):
    x: int = Field(ge=0, le=1000)
    y: int = Field(ge=0, le=1000)


class MonitorInfo(FrozenModel):
    index: int
    device_name: str
    handle: int
    bounds: Rect
    work_area: Rect
    dpi_x: int
    dpi_y: int
    scale_factor: float
    is_primary: bool


class WindowInfo(FrozenModel):
    hwnd: int
    pid: int
    tid: int
    title: str
    class_name: str
    process_name: str
    executable_path: str
    bounds: Rect
    client_bounds: Rect | None = None
    is_visible: bool
    is_minimized: bool
    is_maximized: bool
    is_foreground: bool
    is_cloaked: bool
    z_order: int
    monitor_index: int | None = None
    dpi: int = 96
    desktop_id: str | None = None
    is_on_current_desktop: bool = True


class UIElement(FrozenModel):
    element_id: str
    som_id: int | None = None
    name: str
    control_type: str
    automation_id: str = ""
    class_name: str = ""
    value: str | None = None
    bounds: Rect
    normalized_bounds: Rect | None = None
    center: Point
    normalized_center: NormalizedPoint | None = None
    is_enabled: bool = True
    is_offscreen: bool = False
    is_focused: bool = False
    is_password: bool = False
    is_interactive: bool = False
    patterns: tuple[str, ...] = ()
    depth: int = 0
    parent_id: str | None = None
    hwnd: int = 0
    runtime_id: tuple[int, ...] = ()


class OCRWord(FrozenModel):
    text: str
    bounds: Rect
    normalized_bounds: Rect | None = None


class OCRLine(FrozenModel):
    text: str
    bounds: Rect
    normalized_bounds: Rect | None = None
    words: tuple[OCRWord, ...] = ()


class OCRResult(FrozenModel):
    language: str
    text: str
    lines: tuple[OCRLine, ...] = ()
    elapsed_ms: float = 0.0
    available: bool = True
    note: str | None = None


class CDPTargetInfo(FrozenModel):
    id: str
    title: str
    url: str
    type: str
    ws_url: str
    port: int


class CDPAXNode(FrozenModel):
    node_id: str
    role: str
    name: str
    value: str | None = None
    backend_dom_node_id: int | None = None
    focusable: bool = False
    disabled: bool = False
    bounds: Rect | None = None


class FrameDiffResult(FrozenModel):
    changed: bool
    change_ratio: float
    mean_abs_diff: float
    dirty_rects: tuple[Rect, ...] = ()
    dhash_distance: int = 0


class EncodedImage(FrozenModel):
    format: str
    mime_type: str
    data_base64: str
    width: int
    height: int
    original_width: int
    original_height: int
    scale_x: float
    scale_y: float
    byte_size: int


class WinEventRecord(FrozenModel):
    timestamp_ms: int
    event_id: int
    event_name: str
    hwnd: int
    object_id: int
    child_id: int
    pid: int


class StateDiffSummary(FrozenModel):
    from_state_id: str
    to_state_id: str
    foreground_changed: bool
    added_count: int
    removed_count: int
    changed_count: int
    added_elements: tuple[str, ...] = ()
    removed_elements: tuple[str, ...] = ()
    changed_elements: tuple[str, ...] = ()
    summary_text: str


class UIStateSnapshot(FrozenModel):
    state_id: str
    timestamp_ms: int
    scope_hwnd: int | None = None
    reference_bounds: Rect
    app_family: str = "win32"
    monitors: tuple[MonitorInfo, ...] = ()
    windows: tuple[WindowInfo, ...] = ()
    foreground_window: WindowInfo | None = None
    elements: tuple[UIElement, ...] = ()
    browser_tabs: tuple[dict[str, Any], ...] = ()
    cdp_available: bool = False
    tree_text: str = ""
    ocr: OCRResult | None = None
    cdp_targets: tuple[CDPTargetInfo, ...] = ()
    cdp_nodes: tuple[CDPAXNode, ...] = ()
    screenshot: EncodedImage | None = None
    frame_dhash: int | None = None
    redacted_regions: int = 0
    capture_warning: str | None = None
    is_unchanged: bool = False
    delta_summary: str | None = None
    capture_ms: float = 0.0
    uia_ms: float = 0.0
    total_ms: float = 0.0


class ActionResult(FrozenModel):
    ok: bool
    action: str
    method: str
    state_id_before: str | None = None
    state_id_after: str | None = None
    target_element_id: str | None = None
    coordinates_physical: Point | None = None
    coordinates_normalized: NormalizedPoint | None = None
    verified_change: bool = False
    visual_change_ratio: float = 0.0
    events_observed: int = 0
    elapsed_ms: float = 0.0
    message: str = ""
    diff_summary: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)
