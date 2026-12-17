"""Chromium / Edge / Brave / Firefox desktop browser driver (CDP-first with SendInput fallback)."""

from __future__ import annotations

import asyncio
import concurrent.futures
import os
from pathlib import Path
import time
from typing import Any

from ghosthand.apps.base import AppDriver
from ghosthand.cdp.client import CDPClient
from ghosthand.cdp.discovery import discover_cdp_targets
from ghosthand.cdp.inspector import CDPTabManager
from ghosthand.errors import GhostHandError
from ghosthand.types import ActionResult
from ghosthand.uia.pruner import extract_browser_tabs
from ghosthand.uia.walker import walk_uia_tree


def _run_coro(coro: Any, *, timeout_s: float = 5.0) -> Any:
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if loop and loop.is_running():
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(lambda: asyncio.run(coro)).result(timeout=timeout_s)
    return asyncio.run(coro)


_IN_PROGRESS_EXTS = frozenset({".crdownload", ".part", ".tmp", ".download"})


def _is_in_progress_download(name: str) -> bool:
    low = name.lower()
    suffix = Path(low).suffix
    return suffix in _IN_PROGRESS_EXTS or low.startswith("unconfirmed ")


def _scandir_files(dl_dir: Path) -> list[tuple[str, Path, int, float]]:
    """Scan directory via Win32 FindFirstFileW (os.scandir) so locked .crdownload files are never skipped."""
    rows: list[tuple[str, Path, int, float]] = []
    with os.scandir(dl_dir) as it:
        for entry in it:
            try:
                if not entry.is_file(follow_symlinks=False):
                    continue
                st = entry.stat(follow_symlinks=False)
                recency = max(float(st.st_mtime), float(st.st_ctime))
                rows.append((entry.name, Path(entry.path), int(st.st_size), recency))
            except OSError:
                continue
    return rows


def navigate_browser_via_omnibox(runtime: Any, url: str, *, expected_hwnd: int | None = None) -> None:
    """Reliable omnibox navigation: Ctrl+L -> Ctrl+A -> Backspace -> type URL -> settle -> Enter."""
    if hasattr(runtime, "choreograph_shortcut"):
        runtime.choreograph_shortcut("ctrl+l")
    runtime.keyboard.press_chord("ctrl+l")
    time.sleep(0.09)
    # Select-all + backspace ensures no stale URL or autocomplete suffix survives even if focus didn't auto-select
    runtime.keyboard.press_chord("ctrl+a")
    time.sleep(0.025)
    runtime.keyboard.press_key("backspace")
    time.sleep(0.03)
    runtime.keyboard.type_text(url, press_enter=False)
    time.sleep(0.055)
    runtime.keyboard.press_key("enter")
    time.sleep(0.11)


class BrowserDriver(AppDriver):
    app_id = "browser"
    process_hints = ("chrome.exe", "msedge.exe", "brave.exe", "firefox.exe")
    supported_actions = (
        "navigate",
        "list_tabs",
        "new_tab",
        "close_tab",
        "reopen_tab",
        "next_tab",
        "prev_tab",
        "reload",
        "devtools",
        "find",
        "get_downloads",
    )

    def __init__(self) -> None:
        super().__init__()
        self._download_history: dict[str, tuple[int, float]] = {}

    def _try_cdp_action(self, action: str, params: dict[str, Any], runtime: Any) -> str | None:
        if not runtime.config.cdp.enabled or runtime.config.policy.dry_run:
            return None
        if action not in ("navigate", "new_tab", "close_tab", "reload"):
            return None
        try:
            targets = discover_cdp_targets(
                runtime.config.cdp.ports,
                timeout_s=min(0.2, runtime.config.cdp.connect_timeout_s),
                cache_ttl_s=3.0,
            )
            if not targets:
                return None
            target = targets[0]
            if action == "navigate":
                url = str(params.get("url") or "").strip()
                client = CDPClient(
                    target.ws_url,
                    timeout_s=runtime.config.cdp.connect_timeout_s,
                    allowed_ports=runtime.config.cdp.ports,
                )
                _run_coro(client.navigate(url))
                return f"CDP navigated tab {target.id} to '{url}'"
            if action == "reload":
                client = CDPClient(
                    target.ws_url,
                    timeout_s=runtime.config.cdp.connect_timeout_s,
                    allowed_ports=runtime.config.cdp.ports,
                )
                _run_coro(client.evaluate_js("location.reload()"))
                return f"CDP reloaded tab {target.id}"
            mgr = CDPTabManager()
            if action == "new_tab":
                url = str(params.get("url") or "about:blank").strip()
                mgr.new_tab(port=target.port, url=url, allowed_ports=runtime.config.cdp.ports)
                return f"CDP opened new tab on port {target.port}"
            if action == "close_tab":
                mgr.close_tab(
                    target.port, target.id, allowed_ports=runtime.config.cdp.ports
                )
                return f"CDP closed tab {target.id}"
        except Exception:
            return None
        return None

    def execute(self, action: str, params: dict[str, Any], runtime: Any) -> ActionResult:
        t0 = time.perf_counter()
        dry = runtime.config.policy.dry_run

        if action == "list_tabs":
            if dry:
                return ActionResult(
                    ok=True,
                    action="app.browser.list_tabs",
                    method="dry_run",
                    elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                    message="Dry-run: would list browser tabs",
                    details={"tabs": []},
                )
            if runtime.config.cdp.enabled:
                cdp_targets = discover_cdp_targets(
                    runtime.config.cdp.ports,
                    timeout_s=min(0.15, runtime.config.cdp.connect_timeout_s),
                    cache_ttl_s=2.0,
                )
                if cdp_targets:
                    tabs_cdp = [
                        {"id": t.id, "title": t.title, "url": t.url, "port": t.port}
                        for t in cdp_targets
                    ]
                    return ActionResult(
                        ok=True,
                        action="app.browser.list_tabs",
                        method="app_driver.browser.cdp",
                        elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                        message=f"Found {len(tabs_cdp)} browser tab(s) via CDP",
                        details={"count": len(tabs_cdp), "source": "cdp", "tabs": tabs_cdp},
                    )
            hwnd = self.ensure_target_focused(runtime, hwnd=params.get("hwnd"))
            # Skip descending into web Document subtrees so we reach deep Chromium TabStrip TabItems (depth 8-14)
            # cleanly and fast without burning node budget on page DOM content.
            raw_nodes = walk_uia_tree(
                hwnd=hwnd,
                max_depth=16,
                max_nodes=800,
                walk_timeout_ms=900,
                include_offscreen=False,
                skip_document_children=True,
            )
            tabs_uia = extract_browser_tabs(raw_nodes)
            source = "uia"
            if not tabs_uia and hasattr(runtime, "store"):
                latest = runtime.store.latest()
                if (
                    latest is not None
                    and latest.browser_tabs
                    and (
                        hwnd is None
                        or latest.foreground_window is None
                        or latest.foreground_window.hwnd == hwnd
                    )
                ):
                    tabs_uia = [dict(t) for t in latest.browser_tabs]
                    source = "uia_cached"
            return ActionResult(
                ok=True,
                action="app.browser.list_tabs",
                method="app_driver.browser.uia",
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                message=f"Found {len(tabs_uia)} browser tab(s) via {source}",
                details={"count": len(tabs_uia), "source": source, "hwnd": hwnd, "tabs": tabs_uia},
            )

        if action == "get_downloads":
            home_dir = Path.home().resolve()
            raw_dir = params.get("directory")
            dl_dir = Path(str(raw_dir)).expanduser().resolve() if raw_dir else (home_dir / "Downloads")
            try:
                dl_dir.relative_to(home_dir)
            except ValueError as exc:
                raise GhostHandError(
                    f"Refusing to inspect downloads directory outside user home: '{dl_dir}'",
                    code="policy_blocked",
                ) from exc
            limit = max(1, min(30, int(params.get("limit") or 10)))
            raw_sample = params.get("sample_ms")
            sample_ms = 700 if raw_sample is None else max(0, min(3000, int(raw_sample)))
            if dry:
                return ActionResult(
                    ok=True,
                    action="app.browser.get_downloads",
                    method="dry_run",
                    elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                    message=f"Dry-run: would list downloads in {dl_dir}",
                    details={"directory": str(dl_dir), "files": []},
                )
            if not dl_dir.is_dir():
                return ActionResult(
                    ok=True,
                    action="app.browser.get_downloads",
                    method="app_driver.browser.downloads",
                    elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                    message=f"Downloads folder does not exist: {dl_dir}",
                    details={"directory": str(dl_dir), "count": 0, "files": []},
                )
            first_scan = _scandir_files(dl_dir)
            in_prog_rows = [r for r in first_scan if _is_in_progress_download(r[0])]
            completed_rows = [r for r in first_scan if not _is_in_progress_download(r[0])]
            in_prog_rows.sort(key=lambda r: r[3], reverse=True)
            completed_rows.sort(key=lambda r: r[3], reverse=True)

            # Live growth sampling for in-progress .crdownload/.part files to detect stalled downloads
            t_first = time.perf_counter()
            second_sizes: dict[str, tuple[int, float]] = {}
            actual_sample_s = 0.0
            if in_prog_rows and sample_ms > 0:
                time.sleep(sample_ms / 1000.0)
                t_second = time.perf_counter()
                actual_sample_s = max(0.001, t_second - t_first)
                for _name2, path2, sz2, rec2 in _scandir_files(dl_dir):
                    second_sizes[str(path2)] = (sz2, rec2)

            now_s = time.time()
            now_perf = time.perf_counter()
            # Always keep all active in-progress downloads at the top so they are never cut off by limit
            ordered_rows = in_prog_rows + completed_rows[: max(0, limit - len(in_prog_rows))]
            files_out: list[dict[str, Any]] = []
            stalled_count = 0
            in_progress_count = 0

            for name, p, sz_initial, recency in ordered_rows:
                p_key = str(p)
                in_prog = _is_in_progress_download(name)
                ext = p.suffix.lower()
                sz = sz_initial
                bytes_delta: int | None = None
                speed_kbps: float | None = None
                is_growing: bool | None = None
                is_stalled = False

                if in_prog:
                    in_progress_count += 1
                    if p_key in second_sizes:
                        sz, recency = second_sizes[p_key]
                        bytes_delta = sz - sz_initial
                        speed_kbps = round((bytes_delta / 1024.0) / actual_sample_s, 1)
                        is_growing = bytes_delta > 0
                        if bytes_delta == 0 and (actual_sample_s >= 0.25 or (now_s - recency) >= 3.0):
                            is_stalled = True
                    elif p_key in self._download_history:
                        prev_sz, prev_t = self._download_history[p_key]
                        dt_hist = max(0.001, now_perf - prev_t)
                        bytes_delta = sz - prev_sz
                        speed_kbps = round((bytes_delta / 1024.0) / dt_hist, 1)
                        is_growing = bytes_delta > 0
                        if bytes_delta == 0 and dt_hist >= 1.5:
                            is_stalled = True
                    self._download_history[p_key] = (sz, now_perf)

                item: dict[str, Any] = {
                    "name": name,
                    "size_bytes": sz,
                    "size_mb": round(sz / (1024.0 * 1024.0), 2),
                    "is_in_progress": in_prog,
                    "modified_ago_s": round(max(0.0, now_s - recency), 1),
                    "path": p_key,
                }
                if in_prog:
                    if bytes_delta is not None:
                        item["bytes_delta"] = bytes_delta
                    if speed_kbps is not None:
                        item["speed_kbps"] = speed_kbps
                    if is_growing is not None:
                        item["is_growing"] = is_growing
                    item["is_stalled"] = is_stalled
                    if is_stalled:
                        stalled_count += 1
                        item["warning"] = (
                            f"In-progress download '{name}' appears STALLED (0 bytes written at "
                            f"{item['size_mb']} MB). Cancel and retry via a direct download link."
                        )
                elif ext in (".mp4", ".webm", ".mkv") and sz < 3 * 1024 * 1024:
                    item["warning"] = "Suspiciously small video file (<3 MiB) — may be a partial streaming buffer chunk."
                files_out.append(item)

            return ActionResult(
                ok=True,
                action="app.browser.get_downloads",
                method="app_driver.browser.downloads",
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                message=(
                    f"Listed {len(files_out)} download(s) in {dl_dir} "
                    f"({in_progress_count} in-progress, {stalled_count} stalled)"
                ),
                details={
                    "directory": str(dl_dir),
                    "count": len(files_out),
                    "in_progress_count": in_progress_count,
                    "stalled_count": stalled_count,
                    "files": files_out,
                },
            )

        if action == "navigate":
            url = str(params.get("url") or "").strip()
            if not url:
                raise GhostHandError("navigate requires params['url']", code="invalid_params")
            low = url.lower()
            if not (low == "about:blank" or low.startswith(("http://", "https://"))) or any(
                ord(c) < 32 for c in url
            ):
                raise GhostHandError(
                    f"Blocked unsafe browser navigation URL '{url}'",
                    code="policy_blocked",
                    hint="Only http://, https://, and about:blank URLs are permitted.",
                )
            base_ev_ts = int(time.time() * 1000)
            cdp_msg = self._try_cdp_action(action, params, runtime)
            if cdp_msg is not None:
                return ActionResult(
                    ok=True,
                    action="app.browser.navigate",
                    method="app_driver.browser.cdp",
                    verified_change=True,
                    elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                    message=cdp_msg,
                )
            hwnd = self.ensure_target_focused(runtime, hwnd=params.get("hwnd"))
            if not dry:
                with runtime.input_lock.acquire("app.browser.navigate"):
                    self.verify_window_still_focused(runtime, hwnd)
                    navigate_browser_via_omnibox(runtime, url, expected_hwnd=hwnd)
            events_obs = len(runtime.events.events_since(base_ev_ts)) if getattr(runtime, "events", None) and runtime.events.is_running else 0
            return ActionResult(
                ok=True,
                action="app.browser.navigate",
                method="dry_run" if dry else "app_driver.browser",
                verified_change=not dry,
                events_observed=events_obs,
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                message=f"Navigated to '{url}' (hwnd={hwnd})",
            )

        if action in ("new_tab", "close_tab", "reload"):
            cdp_msg = self._try_cdp_action(action, params, runtime)
            if cdp_msg is not None:
                return ActionResult(
                    ok=True,
                    action=f"app.browser.{action}",
                    method="app_driver.browser.cdp",
                    verified_change=True,
                    elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                    message=cdp_msg,
                )

        base_ev_ts = int(time.time() * 1000)
        hwnd = self.ensure_target_focused(runtime, hwnd=params.get("hwnd"))
        if action == "find":
            query = str(params.get("query") or "")
            if not dry:
                if hasattr(runtime, "choreograph_shortcut"):
                    runtime.choreograph_shortcut("ctrl+f")
                with runtime.input_lock.acquire("app.browser.find"):
                    runtime.keyboard.press_chord("ctrl+f")
                    if query:
                        time.sleep(0.06)
                        self.verify_window_still_focused(runtime, hwnd)
                        runtime.keyboard.type_text(query, press_enter=True)
            events_obs = len(runtime.events.events_since(base_ev_ts)) if getattr(runtime, "events", None) and runtime.events.is_running else 0
            return ActionResult(
                ok=True,
                action="app.browser.find",
                method="dry_run" if dry else "app_driver.browser",
                verified_change=not dry,
                events_observed=events_obs,
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                message=f"Browser find '{query}'",
            )

        chords = {
            "new_tab": "ctrl+t",
            "close_tab": "ctrl+w",
            "reopen_tab": "ctrl+shift+t",
            "next_tab": "ctrl+tab",
            "prev_tab": "ctrl+shift+tab",
            "reload": "ctrl+r",
            "devtools": "ctrl+shift+i",
        }
        if action in chords:
            if not dry:
                if hasattr(runtime, "choreograph_shortcut"):
                    runtime.choreograph_shortcut(chords[action])
                with runtime.input_lock.acquire(f"app.browser.{action}"):
                    runtime.keyboard.press_chord(chords[action])
            events_obs = len(runtime.events.events_since(base_ev_ts)) if getattr(runtime, "events", None) and runtime.events.is_running else 0
            return ActionResult(
                ok=True,
                action=f"app.browser.{action}",
                method="dry_run" if dry else "app_driver.browser",
                verified_change=not dry,
                events_observed=events_obs,
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                message=f"Browser action '{action}' completed",
            )

        raise GhostHandError(f"Unsupported browser action: {action}", code="unsupported_action")
