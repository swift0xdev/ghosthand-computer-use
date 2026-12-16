"""Chromium / Edge / Brave / Firefox desktop browser driver (CDP-first with SendInput fallback)."""

from __future__ import annotations

import asyncio
import concurrent.futures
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
            raw_nodes = walk_uia_tree(
                hwnd=hwnd,
                max_depth=7,
                max_nodes=240,
                walk_timeout_ms=600,
                include_offscreen=False,
            )
            tabs_uia = extract_browser_tabs(raw_nodes)
            return ActionResult(
                ok=True,
                action="app.browser.list_tabs",
                method="app_driver.browser.uia",
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                message=f"Found {len(tabs_uia)} browser tab(s) via UIA",
                details={"count": len(tabs_uia), "source": "uia", "hwnd": hwnd, "tabs": tabs_uia},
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
            now_s = time.time()
            entries: list[tuple[float, Path]] = []
            for p in dl_dir.iterdir():
                if not p.is_file():
                    continue
                try:
                    entries.append((p.stat().st_mtime, p))
                except OSError:
                    continue
            entries.sort(key=lambda item: item[0], reverse=True)
            files_out: list[dict[str, Any]] = []
            for mtime, p in entries[:limit]:
                try:
                    sz = p.stat().st_size
                except OSError:
                    continue
                ext = p.suffix.lower()
                in_prog = ext in (".crdownload", ".part", ".tmp", ".download")
                item: dict[str, Any] = {
                    "name": p.name,
                    "size_bytes": sz,
                    "size_mb": round(sz / (1024.0 * 1024.0), 2),
                    "is_in_progress": in_prog,
                    "modified_ago_s": round(max(0.0, now_s - mtime), 1),
                    "path": str(p),
                }
                if not in_prog and ext in (".mp4", ".webm", ".mkv") and sz < 3 * 1024 * 1024:
                    item["warning"] = "Suspiciously small video file (<3 MiB) — may be a partial streaming buffer chunk."
                files_out.append(item)
            return ActionResult(
                ok=True,
                action="app.browser.get_downloads",
                method="app_driver.browser.downloads",
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                message=f"Listed {len(files_out)} recent download(s) in {dl_dir}",
                details={"directory": str(dl_dir), "count": len(files_out), "files": files_out},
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
            cdp_msg = self._try_cdp_action(action, params, runtime)
            if cdp_msg is not None:
                return ActionResult(
                    ok=True,
                    action="app.browser.navigate",
                    method="app_driver.browser.cdp",
                    elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                    message=cdp_msg,
                )
            hwnd = self.ensure_target_focused(runtime, hwnd=params.get("hwnd"))
            if not dry:
                if hasattr(runtime, "choreograph_shortcut"):
                    runtime.choreograph_shortcut("ctrl+l")
                with runtime.input_lock.acquire("app.browser.navigate"):
                    runtime.keyboard.press_chord("ctrl+l")
                    time.sleep(0.045)
                    # Clear existing omnibox selection/autocomplete before typing exact URL
                    runtime.keyboard.press_key("backspace")
                    time.sleep(0.02)
                    self.verify_window_still_focused(runtime, hwnd)
                    runtime.keyboard.type_text(url, press_enter=True)
            return ActionResult(
                ok=True,
                action="app.browser.navigate",
                method="dry_run" if dry else "app_driver.browser",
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
                    elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                    message=cdp_msg,
                )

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
            return ActionResult(
                ok=True,
                action="app.browser.find",
                method="dry_run" if dry else "app_driver.browser",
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
            return ActionResult(
                ok=True,
                action=f"app.browser.{action}",
                method="dry_run" if dry else "app_driver.browser",
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                message=f"Browser action '{action}' completed",
            )

        raise GhostHandError(f"Unsupported browser action: {action}", code="unsupported_action")
