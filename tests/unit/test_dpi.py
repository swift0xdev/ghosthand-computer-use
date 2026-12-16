"""Unit tests for DPI and normalized coordinate transformations."""

from __future__ import annotations

from ghosthand.types import NormalizedPoint, Point, Rect
from ghosthand.win32.dpi import (
    logical_to_physical_point,
    normalized_to_physical_point,
    physical_to_logical_point,
    physical_to_normalized_point,
    physical_to_normalized_rect,
)


def test_logical_physical_roundtrip_at_150_percent_dpi() -> None:
    dpi = 144  # 150%
    phys = Point(x=1500, y=900)
    logical = physical_to_logical_point(phys, dpi)
    assert logical == Point(x=1000, y=600)
    back = logical_to_physical_point(logical, dpi)
    assert back == phys


def test_normalized_point_multi_monitor_negative_offset() -> None:
    # Secondary monitor on left (-1920..0) + primary (0..1920)
    ref = Rect(left=-1920, top=0, right=1920, bottom=1080)
    center = Point(x=0, y=540)
    norm = physical_to_normalized_point(center, ref)
    assert norm == NormalizedPoint(x=500, y=500)

    back = normalized_to_physical_point(norm, ref)
    assert abs(back.x - 0) <= 1
    assert abs(back.y - 540) <= 1


def test_normalized_point_clamps_out_of_bounds() -> None:
    ref = Rect(left=100, top=100, right=1100, bottom=1100)
    norm = physical_to_normalized_point(Point(x=-500, y=5000), ref)
    assert norm == NormalizedPoint(x=0, y=1000)

    phys = normalized_to_physical_point(NormalizedPoint(x=1000, y=1000), ref)
    assert phys == Point(x=1099, y=1099)


def test_physical_to_normalized_rect() -> None:
    ref = Rect(left=0, top=0, right=2000, bottom=1000)
    box = Rect(left=500, top=250, right=1500, bottom=750)
    norm = physical_to_normalized_rect(box, ref)
    assert norm == Rect(left=250, top=250, right=750, bottom=750)
