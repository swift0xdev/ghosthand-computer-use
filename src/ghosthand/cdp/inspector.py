"""Deep CDP browser & Electron inspection: Shadow-DOM piercing, tab manager, console/network diagnostics, file uploads."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import urllib.parse
import urllib.request
from typing import Any
from collections.abc import Sequence

import websockets

from ghosthand.cdp.client import (
    send_cdp_command,
    validate_cdp_navigation_url,
    validate_cdp_port,
    validate_cdp_target_id,
    validate_cdp_ws_url,
)
from ghosthand.cdp.discovery import discover_cdp_targets
from ghosthand.errors import CDPError
from ghosthand.types import CDPTargetInfo, FrozenModel


class CDPConsoleEntry(FrozenModel):
    level: str
    text: str
    source: str = ""
    timestamp: float = 0.0


class CDPNetworkEvent(FrozenModel):
    request_id: str
    url: str
    method: str = "GET"
    status: int | None = None
    resource_type: str = ""
    failed_reason: str | None = None


class CDPDiagnosticsReport(FrozenModel):
    ws_url: str
    console_entries: tuple[CDPConsoleEntry, ...] = ()
    console_errors: int = 0
    network_events: tuple[CDPNetworkEvent, ...] = ()
    failed_requests: int = 0


def build_shadow_dom_query_js(selector: str, *, pierce_shadow: bool = True) -> str:
    """Build self-contained JS that locates an element across normal DOM or Shadow DOM boundaries."""
    sel_json = json.dumps(selector)
    if not pierce_shadow:
        return f"document.querySelector({sel_json})"
    return (
        "((sel) => {"
        "  const direct = document.querySelector(sel);"
        "  if (direct) return direct;"
        "  const parts = sel.split('>>>').map(s => s.trim()).filter(Boolean);"
        "  if (parts.length > 1) {"
        "    let root = document;"
        "    for (let i = 0; i < parts.length; i++) {"
        "      const node = root.querySelector(parts[i]);"
        "      if (!node) return null;"
        "      if (i === parts.length - 1) return node;"
        "      if (!node.shadowRoot) return null;"
        "      root = node.shadowRoot;"
        "    }"
        "  }"
        "  const walk = (root) => {"
        "    const hit = root.querySelector(sel);"
        "    if (hit) return hit;"
        "    for (const el of root.querySelectorAll('*')) {"
        "      if (el.shadowRoot) {"
        "        const sub = walk(el.shadowRoot);"
        "        if (sub) return sub;"
        "      }"
        "    }"
        "    return null;"
        "  };"
        "  return walk(document);"
        f"}})({sel_json})"
    )


class CDPTabManager:
    """Manage Chromium/Electron browser tabs via localhost DevTools HTTP endpoints."""

    def list_tabs(
        self, ports: Sequence[int] = (9222, 9223, 9229, 9333), *, timeout_s: float = 0.8
    ) -> list[CDPTargetInfo]:
        return discover_cdp_targets(ports=ports, timeout_s=timeout_s)

    def new_tab(
        self,
        port: int = 9222,
        url: str = "about:blank",
        *,
        timeout_s: float = 2.0,
        allowed_ports: Sequence[int] | None = None,
    ) -> dict[str, Any]:
        safe_port = validate_cdp_port(port, allowed_ports=allowed_ports)
        safe_url = validate_cdp_navigation_url(url)
        encoded_url = urllib.parse.quote(safe_url, safe=":/?&=#")
        endpoint = f"http://127.0.0.1:{safe_port}/json/new?{encoded_url}"
        req = urllib.request.Request(endpoint, method="PUT")
        try:
            with urllib.request.urlopen(req, timeout=timeout_s) as resp:
                return dict(json.loads(resp.read().decode("utf-8")))
        except Exception as exc:
            raise CDPError(f"Failed to open new CDP tab on port {safe_port}: {exc}") from exc

    def activate_tab(
        self,
        port: int,
        target_id: str,
        *,
        timeout_s: float = 2.0,
        allowed_ports: Sequence[int] | None = None,
    ) -> bool:
        safe_port = validate_cdp_port(port, allowed_ports=allowed_ports)
        safe_tid = validate_cdp_target_id(target_id)
        endpoint = f"http://127.0.0.1:{safe_port}/json/activate/{safe_tid}"
        try:
            with urllib.request.urlopen(endpoint, timeout=timeout_s) as resp:
                return resp.status == 200
        except Exception as exc:
            raise CDPError(f"Failed to activate CDP tab {safe_tid}: {exc}") from exc

    def close_tab(
        self,
        port: int,
        target_id: str,
        *,
        timeout_s: float = 2.0,
        allowed_ports: Sequence[int] | None = None,
    ) -> bool:
        safe_port = validate_cdp_port(port, allowed_ports=allowed_ports)
        safe_tid = validate_cdp_target_id(target_id)
        endpoint = f"http://127.0.0.1:{safe_port}/json/close/{safe_tid}"
        try:
            with urllib.request.urlopen(endpoint, timeout=timeout_s) as resp:
                return resp.status == 200
        except Exception as exc:
            raise CDPError(f"Failed to close CDP tab {safe_tid}: {exc}") from exc


class CDPInspector:
    """Deep CDP client supporting Shadow-DOM queries, selector waits, file uploads, and console/network capture."""

    def __init__(
        self,
        ws_url: str,
        *,
        timeout_s: float = 5.0,
        allowed_ports: Sequence[int] | None = None,
    ) -> None:
        self.ws_url = validate_cdp_ws_url(ws_url, allowed_ports=allowed_ports)
        self.timeout_s = timeout_s
        self._msg_id = 0

    async def _call(self, ws: Any, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self._msg_id += 1
        return await send_cdp_command(
            ws, self._msg_id, method, params, timeout_s=self.timeout_s
        )

    async def wait_for_selector(
        self,
        selector: str,
        *,
        timeout_ms: int = 5000,
        poll_interval_ms: int = 120,
        pierce_shadow: bool = True,
    ) -> dict[str, Any]:
        finder = build_shadow_dom_query_js(selector, pierce_shadow=pierce_shadow)
        expr = (
            "(() => {"
            f"const el = {finder};"
            "if (!el) return {found: false};"
            "const r = el.getBoundingClientRect();"
            "return {found: true, tag: el.tagName, visible: r.width > 0 && r.height > 0, "
            "text: (el.innerText || el.value || '').slice(0, 120), "
            "rect: {left: r.left, top: r.top, right: r.right, bottom: r.bottom}};"
            "})()"
        )
        async with websockets.connect(self.ws_url, open_timeout=self.timeout_s) as ws:
            await self._call(ws, "Runtime.enable")
            deadline = asyncio.get_running_loop().time() + (timeout_ms / 1000.0)
            while True:
                res = await self._call(
                    ws,
                    "Runtime.evaluate",
                    {"expression": expr, "returnByValue": True},
                )
                val = (res.get("result") or {}).get("value") or {}
                if isinstance(val, dict) and val.get("found"):
                    return val
                if asyncio.get_running_loop().time() >= deadline:
                    raise CDPError(f"Timed out waiting for selector '{selector}' ({timeout_ms}ms)")
                await asyncio.sleep(poll_interval_ms / 1000.0)

    async def click_deep(self, selector: str, *, pierce_shadow: bool = True) -> dict[str, Any]:
        finder = build_shadow_dom_query_js(selector, pierce_shadow=pierce_shadow)
        expr = (
            "(() => {"
            f"const el = {finder};"
            "if (!el) return {ok: false, reason: 'selector_not_found'};"
            "el.scrollIntoView({block: 'center', inline: 'center'});"
            "el.click();"
            "return {ok: true, tag: el.tagName, text: (el.innerText || '').slice(0, 80)};"
            "})()"
        )
        async with websockets.connect(self.ws_url, open_timeout=self.timeout_s) as ws:
            await self._call(ws, "Runtime.enable")
            res = await self._call(
                ws, "Runtime.evaluate", {"expression": expr, "returnByValue": True}
            )
            val = (res.get("result") or {}).get("value")
            if not isinstance(val, dict) or not val.get("ok"):
                raise CDPError(f"Deep click failed for '{selector}': {val}")
            return val

    async def fill_deep(
        self, selector: str, text: str, *, submit: bool = False, pierce_shadow: bool = True
    ) -> dict[str, Any]:
        finder = build_shadow_dom_query_js(selector, pierce_shadow=pierce_shadow)
        expr = (
            "(() => {"
            f"const el = {finder};"
            "if (!el) return {ok: false, reason: 'selector_not_found'};"
            "el.focus();"
            f"const val = {json.dumps(text)};"
            "const p = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value') "
            "|| Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value');"
            "if (p && p.set && (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement)) "
            "p.set.call(el, val); else el.value = val;"
            "el.dispatchEvent(new Event('input', {bubbles: true}));"
            "el.dispatchEvent(new Event('change', {bubbles: true}));"
            f"if ({'true' if submit else 'false'} && el.form) el.form.requestSubmit();"
            "return {ok: true, tag: el.tagName};"
            "})()"
        )
        async with websockets.connect(self.ws_url, open_timeout=self.timeout_s) as ws:
            await self._call(ws, "Runtime.enable")
            res = await self._call(
                ws, "Runtime.evaluate", {"expression": expr, "returnByValue": True}
            )
            val = (res.get("result") or {}).get("value")
            if not isinstance(val, dict) or not val.get("ok"):
                raise CDPError(f"Deep fill failed for '{selector}': {val}")
            return val

    async def set_file_input(self, selector: str, file_paths: list[str]) -> dict[str, Any]:
        validated_files: list[str] = []
        for raw_fp in file_paths:
            cleaned = str(raw_fp).strip()
            if cleaned.startswith(("\\\\", "//")):
                raise CDPError(f"UNC network paths are blocked in set_file_input: '{cleaned}'")
            resolved = Path(cleaned).expanduser()
            if not resolved.is_file():
                raise CDPError(f"Local upload file does not exist: '{cleaned}'")
            validated_files.append(str(resolved.resolve()))
        async with websockets.connect(self.ws_url, open_timeout=self.timeout_s) as ws:
            await self._call(ws, "DOM.enable")
            doc = await self._call(ws, "DOM.getDocument", {"depth": -1, "pierce": True})
            root_id = (doc.get("root") or {}).get("nodeId")
            q = await self._call(
                ws,
                "DOM.querySelector",
                {"nodeId": root_id, "selector": selector},
            )
            node_id = q.get("nodeId")
            if not node_id:
                raise CDPError(f"File input selector '{selector}' not found")
            await self._call(
                ws,
                "DOM.setFileInputFiles",
                {"nodeId": node_id, "files": validated_files},
            )
            return {"ok": True, "files": validated_files, "node_id": node_id}

    async def capture_diagnostics(self, *, duration_ms: int = 1200) -> CDPDiagnosticsReport:
        console_entries: list[CDPConsoleEntry] = []
        requests_by_id: dict[str, CDPNetworkEvent] = {}

        async with websockets.connect(self.ws_url, open_timeout=self.timeout_s) as ws:
            await self._call(ws, "Runtime.enable")
            await self._call(ws, "Log.enable")
            await self._call(ws, "Network.enable")

            end_at = asyncio.get_running_loop().time() + (duration_ms / 1000.0)
            while True:
                rem = end_at - asyncio.get_running_loop().time()
                if rem <= 0:
                    break
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=min(0.25, rem))
                except TimeoutError:
                    continue
                msg = json.loads(raw)
                method = msg.get("method")
                params = msg.get("params") or {}

                if method == "Runtime.consoleAPICalled":
                    level = str(params.get("type") or "log")
                    args = params.get("args") or []
                    text = " ".join(str(a.get("value", a.get("description", ""))) for a in args)
                    console_entries.append(
                        CDPConsoleEntry(
                            level=level,
                            text=text[:400],
                            source="console",
                            timestamp=float(params.get("timestamp") or 0.0),
                        )
                    )
                elif method == "Runtime.exceptionThrown":
                    details = params.get("exceptionDetails") or {}
                    console_entries.append(
                        CDPConsoleEntry(
                            level="error",
                            text=str(details.get("text") or "Uncaught exception")[:400],
                            source="exception",
                            timestamp=float(params.get("timestamp") or 0.0),
                        )
                    )
                elif method == "Log.entryAdded":
                    entry = params.get("entry") or {}
                    console_entries.append(
                        CDPConsoleEntry(
                            level=str(entry.get("level") or "info"),
                            text=str(entry.get("text") or "")[:400],
                            source=str(entry.get("source") or "log"),
                            timestamp=float(entry.get("timestamp") or 0.0),
                        )
                    )
                elif method == "Network.requestWillBeSent":
                    rid = str(params.get("requestId") or "")
                    req = params.get("request") or {}
                    requests_by_id[rid] = CDPNetworkEvent(
                        request_id=rid,
                        url=str(req.get("url") or "")[:300],
                        method=str(req.get("method") or "GET"),
                        resource_type=str(params.get("type") or ""),
                    )
                elif method == "Network.responseReceived":
                    rid = str(params.get("requestId") or "")
                    resp = params.get("response") or {}
                    prev = requests_by_id.get(rid)
                    if prev is not None:
                        requests_by_id[rid] = prev.model_copy(
                            update={"status": int(resp.get("status") or 0)}
                        )
                elif method == "Network.loadingFailed":
                    rid = str(params.get("requestId") or "")
                    prev = requests_by_id.get(rid)
                    if prev is not None:
                        requests_by_id[rid] = prev.model_copy(
                            update={"failed_reason": str(params.get("errorText") or "failed")}
                        )

        net_list = tuple(requests_by_id.values())
        err_cnt = sum(1 for c in console_entries if c.level in ("error", "assert"))
        fail_cnt = sum(
            1 for n in net_list if n.failed_reason is not None or (n.status is not None and n.status >= 400)
        )
        return CDPDiagnosticsReport(
            ws_url=self.ws_url,
            console_entries=tuple(console_entries[:100]),
            console_errors=err_cnt,
            network_events=net_list[:100],
            failed_requests=fail_cnt,
        )
