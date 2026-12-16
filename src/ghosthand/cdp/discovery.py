"""Fast parallel local Chromium/Edge/Brave/Electron DevTools endpoint & tab discovery."""

from __future__ import annotations

import concurrent.futures
import json
import socket
import threading
import time
import urllib.request
from collections.abc import Sequence

from ghosthand.types import CDPTargetInfo

_CACHE_LOCK = threading.Lock()
_CACHE_KEY: tuple[int, ...] = ()
_CACHE_TS: float = 0.0
_CACHE_VAL: list[CDPTargetInfo] = []


def _probe_single_port(port: int, timeout_s: float) -> list[CDPTargetInfo]:
    # Fast TCP pre-check avoids slow urllib retry stalls on closed localhost ports
    tcp_timeout = min(0.10, max(0.03, timeout_s))
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=tcp_timeout):
            pass
    except OSError:
        return []

    url = f"http://127.0.0.1:{port}/json/list"
    try:
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        entries = json.loads(raw)
    except Exception:
        return []

    if not isinstance(entries, list):
        return []

    out: list[CDPTargetInfo] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        ws_url = str(entry.get("webSocketDebuggerUrl") or "")
        if not ws_url:
            continue
        target_type = str(entry.get("type") or "page")
        if target_type not in ("page", "webview", "app"):
            continue
        out.append(
            CDPTargetInfo(
                id=str(entry.get("id") or ""),
                title=str(entry.get("title") or ""),
                url=str(entry.get("url") or ""),
                type=target_type,
                ws_url=ws_url,
                port=int(port),
            )
        )
    return out


def discover_cdp_targets(
    ports: Sequence[int] = (9222, 9223, 9229, 9333),
    *,
    timeout_s: float = 0.4,
    cache_ttl_s: float = 0.0,
) -> list[CDPTargetInfo]:
    """Probe localhost DevTools debugging ports in parallel and return open page/app targets."""
    global _CACHE_KEY, _CACHE_TS, _CACHE_VAL
    port_tuple = tuple(int(p) for p in ports)
    if not port_tuple:
        return []

    if cache_ttl_s > 0.0:
        with _CACHE_LOCK:
            if _CACHE_KEY == port_tuple and (time.perf_counter() - _CACHE_TS) <= cache_ttl_s:
                return list(_CACHE_VAL)

    targets: list[CDPTargetInfo] = []
    max_workers = min(8, len(port_tuple))
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
        futs = [pool.submit(_probe_single_port, p, timeout_s) for p in port_tuple]
        for fut in futs:
            try:
                targets.extend(fut.result())
            except Exception:
                continue

    if cache_ttl_s > 0.0:
        with _CACHE_LOCK:
            _CACHE_KEY = port_tuple
            _CACHE_TS = time.perf_counter()
            _CACHE_VAL = list(targets)
    return targets
