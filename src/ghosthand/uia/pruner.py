"""Semantic UIA tree pruner: filters container noise, assigns deterministic IDs, renders compact text."""

from __future__ import annotations

from collections.abc import Sequence
import re
from typing import Any

from ghosthand.policy.redactor import is_sensitive_element
from ghosthand.types import Point, Rect, UIElement
from ghosthand.uia.walker import RawUIANode
from ghosthand.win32.dpi import physical_to_normalized_point, physical_to_normalized_rect

INTERACTIVE_CONTROL_TYPES = frozenset(
    {
        "Button",
        "CheckBox",
        "ComboBox",
        "Edit",
        "Hyperlink",
        "ListItem",
        "MenuItem",
        "RadioButton",
        "ScrollBar",
        "Slider",
        "Spinner",
        "SplitButton",
        "TabItem",
        "TreeItem",
        "DataItem",
        "Document",
    }
)

INFORMATIVE_TEXT_TYPES = frozenset({"Text", "StatusBar", "TitleBar", "HeaderItem"})
NOISE_CONTAINER_TYPES = frozenset({"Pane", "Group", "Custom", "Separator", "Thumb", "Image"})
BROWSER_CHROME_TYPES = frozenset({"TitleBar", "ToolBar", "Tab", "TabItem", "MenuBar", "StatusBar"})
BROWSER_CHROME_NAME_HINTS = frozenset(
    {
        "address and search bar",
        "reload",
        "back",
        "forward",
        "extensions",
        "new tab",
        "minimize",
        "maximize",
        "close",
        "bookmarks",
        "favorites",
    }
)


def is_node_interactive(node: RawUIANode) -> bool:
    if node.control_type in INTERACTIVE_CONTROL_TYPES:
        return True
    actionable_patterns = {"Invoke", "Value", "Toggle", "SelectionItem", "ExpandCollapse", "RangeValue"}
    return bool(actionable_patterns.intersection(node.patterns))


_MEM_SUFFIX_RE = re.compile(r"\s*-\s*(?:High\s+)?[Mm]emory\s+usage\s*-\s*[\d.]+\s*[KMG]B\s*$")
_MEDIA_STREAM_URL_RE = re.compile(
    r"(?:googlevideo\.com|videoplayback(?:\b|[/?&#_-])|\.m3u8\b|manifest\.googlevideo)",
    re.IGNORECASE,
)
_BROWSER_PROC_NAMES = frozenset({"chrome.exe", "msedge.exe", "brave.exe", "firefox.exe", "vivaldi.exe", "opera.exe"})


def detect_raw_media_stream(
    fg_window: Any | None,
    snap: Any | None = None,
) -> str | None:
    """Detect when the active browser tab is a raw media playback stream (e.g. googlevideo videoplayback)."""
    proc = str(getattr(fg_window, "process_name", "") or "").lower().strip()
    if proc and proc not in _BROWSER_PROC_NAMES:
        return None

    candidates: list[str] = []
    title = str(getattr(fg_window, "title", "") or "").strip()
    if title:
        candidates.append(title)

    if snap is not None:
        snap_fg = getattr(snap, "foreground_window", None)
        same_win = (
            fg_window is None
            or snap_fg is None
            or getattr(snap_fg, "hwnd", 0) == getattr(fg_window, "hwnd", -1)
        )
        if same_win:
            snap_title = getattr(snap_fg, "title", None) if snap_fg is not None else None
            if snap_title:
                candidates.append(str(snap_title))
            for tab in getattr(snap, "browser_tabs", ()) or ():
                if isinstance(tab, dict) and tab.get("is_focused") and tab.get("title"):
                    candidates.append(str(tab["title"]))
            for el in getattr(snap, "elements", ()) or ():
                ct = getattr(el, "control_type", None)
                if ct in ("Document", "Edit", "ComboBox", "Pane", "Window"):
                    el_name = getattr(el, "name", None)
                    if el_name:
                        candidates.append(str(el_name))
                    el_val = getattr(el, "value", None)
                    if el_val:
                        candidates.append(str(el_val))

    for text in candidates:
        m = _MEDIA_STREAM_URL_RE.search(text)
        if m:
            matched = m.group(0)
            return (
                f"Active browser document is a raw media stream ('{matched}'). "
                "Pressing Ctrl+S on a videoplayback tab typically stalls or saves a truncated streaming buffer chunk. "
                "Close this tab and use a direct download link or yt-dlp instead."
            )
    return None


_BROWSER_SUFFIX_RE = re.compile(
    r"\s*[-–—]\s*(?:Brave|Google Chrome|Microsoft\s*Edge|Mozilla Firefox|Vivaldi|Opera)\s*$",
    re.IGNORECASE,
)


def detect_modal_dialog(fg_window: Any | None, elements: Sequence[UIElement] = ()) -> bool:
    """Detect whether the active foreground surface is a modal Win32/WinUI dialog popup."""
    cls = str(getattr(fg_window, "class_name", "") or "").strip()
    if cls == "#32770":
        return True
    for el in elements[:25]:
        if el.class_name in ("#32770", "ContentDialog", "Popup") and el.control_type in ("Window", "Dialog", "Pane"):
            return True
        if el.control_type == "Dialog":
            return True
    return False


def detect_collapsed_document(app_family: str, elements: Sequence[UIElement]) -> str | None:
    """Warn when a Chromium <Document> exists but exposes 0 child UIA nodes (e.g. virtualized SPA scroll)."""
    if app_family != "chromium" or not elements:
        return None
    doc_ids = {e.element_id for e in elements if e.control_type == "Document"}
    if not doc_ids:
        return None
    has_child = any(e.parent_id in doc_ids for e in elements)
    if not has_child:
        return (
            "Chromium <Document> currently exposes 0 child UIA nodes (common during rapid virtualized "
            "React/SPA scrolling). Use observe_desktop(include_screenshot=True, include_ocr=True) or "
            "a fresh navigate to re-hydrate the accessibility subtree."
        )
    return None


def extract_browser_tabs(raw_nodes: Sequence[RawUIANode]) -> list[dict[str, Any]]:
    """Extract lightweight top-bar browser TabItem titles (excluding in-page ARIA Document tabs).

    Marks the active tab using SelectionItemPattern.IsSelected (and HasKeyboardFocus), with a
    secondary fallback matching the root browser Window title when Chromium omits IsSelected.
    """
    in_doc: set[int] = set()
    tabs: list[dict[str, Any]] = []
    seen_keys: set[tuple[Any, ...]] = set()
    root_title = ""
    if raw_nodes:
        root_title = _BROWSER_SUFFIX_RE.sub("", raw_nodes[0].name.strip()).strip().lower()

    for node in raw_nodes:
        if node.control_type == "Document" or (node.parent_raw_id is not None and node.parent_raw_id in in_doc):
            in_doc.add(node.raw_id)
            continue
        if node.control_type == "TabItem" and node.name.strip():
            clean_title = _MEM_SUFFIX_RE.sub("", node.name.strip()).strip()
            if not clean_title:
                continue
            # Deduplicate by UIA RuntimeId (or screen position) so two distinct open tabs
            # sharing the same page title are NEVER collapsed into one entry.
            dedup_key: tuple[Any, ...] = (
                ("rid", node.runtime_id)
                if node.runtime_id
                else ("pos", node.bounds.left, node.bounds.top, clean_title)
            )
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)
            is_selected = bool(node.is_selected)
            is_active = bool(is_selected or node.is_focused)
            tabs.append(
                {
                    "index": len(tabs),
                    "title": clean_title[:140],
                    "is_active": is_active,
                    "is_selected": is_selected,
                    "is_focused": bool(node.is_focused),
                }
            )

    # Secondary fallback: if no TabItem reported IsSelected/HasKeyboardFocus, match root Window title
    # (iterate in reverse so a newly opened duplicate-title tab on the right is marked active).
    if tabs and root_title and not any(t["is_active"] for t in tabs):
        for tab in reversed(tabs):
            low_t = str(tab["title"]).lower()
            if low_t == root_title or root_title.startswith(low_t) or low_t.startswith(root_title):
                tab["is_active"] = True
                break
    return tabs


def should_keep_node(
    node: RawUIANode,
    *,
    include_offscreen: bool = False,
    extra_noise_classes: frozenset[str] = frozenset(),
    content_only: bool = False,
    in_document: bool = False,
) -> bool:
    if node.depth == 0:
        return True
    if not include_offscreen and node.is_offscreen:
        return False
    if node.bounds.is_empty():
        return False
    # Browser chrome stripping applies ONLY outside web Documents; in-page ARIA Tab/TabItem/ToolBar
    # controls (e.g. YouTube channel Videos/Shorts/Playlists tabs) MUST be preserved!
    if content_only and not in_document:
        if node.control_type in BROWSER_CHROME_TYPES:
            return False
        if node.name.strip().lower() in BROWSER_CHROME_NAME_HINTS:
            return False
    if node.class_name in extra_noise_classes and not is_node_interactive(node):
        return False
    if is_node_interactive(node):
        return True
    if node.control_type in INFORMATIVE_TEXT_TYPES and bool(node.name or node.value):
        return True
    if node.is_focused and bool(node.name or node.automation_id or node.value):
        return True
    if node.control_type not in NOISE_CONTAINER_TYPES and bool(node.name):
        return True
    return False


def prune_uia_nodes(
    raw_nodes: Sequence[RawUIANode],
    *,
    reference_bounds: Rect,
    max_elements: int = 180,
    include_offscreen: bool = False,
    extra_noise_classes: frozenset[str] = frozenset(),
    content_only: bool = False,
) -> list[UIElement]:
    """Prune raw UIA tree into clean semantic UIElements with deterministic IDs & SoM numbers."""
    raw_to_elem_id: dict[int, str] = {}
    kept: list[UIElement] = []
    seen_signatures: set[tuple[str, str, int, int, int, int]] = set()
    in_document_ids: set[int] = set()
    has_document = any(n.control_type == "Document" for n in raw_nodes)
    is_file_dialog = bool(raw_nodes and raw_nodes[0].class_name == "#32770")
    items_view_ids: set[int] = set()
    items_view_kept_children = 0
    som_counter = 0

    for node in raw_nodes:
        if len(kept) >= max_elements:
            break

        # Track Document subtrees so in-page ARIA TabItems/ToolBars are never stripped by content_only
        in_doc = node.parent_raw_id is not None and node.parent_raw_id in in_document_ids
        if node.control_type == "Document" or in_doc:
            in_document_ids.add(node.raw_id)

        # Strict browser content_only mode: once a web Document exists, prune ALL non-root browser chrome
        # siblings outside the Document subtree (window buttons, Brave Shields, extensions, bookmark bar)
        if content_only and has_document and node.depth > 0 and node.raw_id not in in_document_ids:
            continue

        # Compact #32770 Open/Save File Dialogs: collapse noisy Items View file rows/columns
        # so Save/Cancel/File name controls stay compact and never overflow to output.txt
        if is_file_dialog:
            in_items_view = node.parent_raw_id is not None and node.parent_raw_id in items_view_ids
            is_items_view_root = (
                node.control_type == "List" and node.name.strip().lower() == "items view"
            ) or node.class_name == "UIItemsView"
            if is_items_view_root:
                items_view_ids.add(node.raw_id)
            elif in_items_view:
                items_view_ids.add(node.raw_id)
                if node.control_type in ("Header", "HeaderItem", "Group", "Edit", "Text"):
                    continue
                if items_view_kept_children >= 3:
                    continue
                items_view_kept_children += 1

        if not should_keep_node(
            node,
            include_offscreen=include_offscreen,
            extra_noise_classes=extra_noise_classes,
            content_only=content_only,
            in_document=in_doc,
        ):
            continue

        sig = (
            node.control_type,
            node.name,
            node.bounds.left,
            node.bounds.top,
            node.bounds.right,
            node.bounds.bottom,
        )
        if node.depth > 0 and sig in seen_signatures:
            continue
        seen_signatures.add(sig)

        interactive = is_node_interactive(node)
        som_id: int | None = None
        if interactive and not node.is_offscreen and not node.bounds.is_empty():
            som_counter += 1
            som_id = som_counter

        elem_id = f"e{len(kept) + 1}"
        raw_to_elem_id[node.raw_id] = elem_id

        parent_elem_id: str | None = None
        if node.parent_raw_id is not None:
            parent_elem_id = raw_to_elem_id.get(node.parent_raw_id)

        center = Point(x=node.bounds.center_x, y=node.bounds.center_y)
        norm_center = physical_to_normalized_point(center, reference_bounds)
        norm_bounds = physical_to_normalized_rect(node.bounds, reference_bounds)

        raw_val = (
            "***"
            if node.is_password
            else (node.value[:240] if node.value is not None else None)
        )
        candidate = UIElement(
            element_id=elem_id,
            som_id=som_id,
            name=node.name[:240],
            control_type=node.control_type,
            automation_id=node.automation_id[:120],
            class_name=node.class_name[:120],
            value=raw_val,
            bounds=node.bounds,
            normalized_bounds=norm_bounds,
            center=center,
            normalized_center=norm_center,
            is_enabled=node.is_enabled,
            is_offscreen=node.is_offscreen,
            is_focused=node.is_focused,
            is_password=node.is_password,
            is_interactive=interactive,
            patterns=node.patterns,
            depth=node.depth,
            parent_id=parent_elem_id,
            hwnd=node.hwnd,
            runtime_id=node.runtime_id,
        )
        if candidate.value is not None and candidate.value != "***" and is_sensitive_element(candidate):
            candidate = candidate.model_copy(update={"value": "***"})
        kept.append(candidate)

    return kept


def reproject_elements(
    elements: Sequence[UIElement], reference_bounds: Rect
) -> list[UIElement]:
    """Recompute normalized_bounds & normalized_center against a final reference rectangle."""
    out: list[UIElement] = []
    for elem in elements:
        out.append(
            elem.model_copy(
                update={
                    "normalized_bounds": physical_to_normalized_rect(
                        elem.bounds, reference_bounds
                    ),
                    "normalized_center": physical_to_normalized_point(
                        elem.center, reference_bounds
                    ),
                }
            )
        )
    return out


def format_ui_tree_text(
    elements: Sequence[UIElement], *, max_lines: int = 180
) -> str:
    """Format pruned elements into a compact LLM-readable tree with folded overflow summaries."""
    lines: list[str] = []
    for elem in elements[:max_lines]:
        indent = "  " * min(elem.depth, 6)
        som_tag = f"[#{elem.som_id}] " if elem.som_id is not None else ""
        label = elem.name or elem.automation_id or "(unnamed)"
        val_part = f' val="{elem.value}"' if elem.value is not None else ""
        focus_part = " *FOCUSED*" if elem.is_focused else ""
        disabled_part = " (disabled)" if not elem.is_enabled else ""
        norm = elem.normalized_center
        coord_part = f" @({norm.x},{norm.y})" if norm is not None else ""
        pats = f" [{','.join(elem.patterns)}]" if elem.patterns else ""
        lines.append(
            f"{indent}{elem.element_id} {som_tag}{elem.control_type} \"{label}\"{val_part}{coord_part}{pats}{focus_part}{disabled_part}"
        )
    if len(elements) > max_lines:
        omitted = elements[max_lines:]
        interactive_omitted = sum(1 for e in omitted if e.is_interactive)
        lines.append(
            f"... ({len(omitted)} more elements folded, {interactive_omitted} interactive; use search_ui_elements or inspect_element)"
        )
    return "\n".join(lines)
