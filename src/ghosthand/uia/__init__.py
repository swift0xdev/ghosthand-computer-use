"""Native COM IUIAutomation engine with dedicated STA thread, CacheRequest, adapters, pruner, patterns, and search."""

from __future__ import annotations

from ghosthand.uia.adapters import AppAdapterProfile, detect_app_family, get_adapter_profile
from ghosthand.uia.com import UIAComWorker, get_uia_worker
from ghosthand.uia.patterns import execute_element_pattern, read_element_text_pattern
from ghosthand.uia.pruner import format_ui_tree_text, prune_uia_nodes
from ghosthand.uia.search import find_matching_elements, score_element_match
from ghosthand.uia.walker import walk_uia_tree

__all__ = [
    "AppAdapterProfile",
    "UIAComWorker",
    "detect_app_family",
    "execute_element_pattern",
    "find_matching_elements",
    "format_ui_tree_text",
    "get_adapter_profile",
    "get_uia_worker",
    "prune_uia_nodes",
    "read_element_text_pattern",
    "score_element_match",
    "walk_uia_tree",
]
