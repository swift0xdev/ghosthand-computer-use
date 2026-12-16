"""Async WebSocket CDP client for AXTree snapshots, DOM clicks, typing, JS eval, and navigation."""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any
from collections.abc import Sequence
import urllib.parse

import websockets

from ghosthand.errors import CDPError
from ghosthand.types import CDPAXNode

_TARGET_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def validate_cdp_port(port: int, *, allowed_ports: Sequence[int] | None = None) -> int:
    p = int(port)
    if p < 1024 or p > 65535:
        raise CDPError(f"Invalid CDP port {port}: must be between 1024 and 65535")
    if allowed_ports and p not in allowed_ports:
        raise CDPError(
            f"CDP port {p} is outside configured cdp.ports allowlist {list(allowed_ports)}",
            hint="Add the DevTools port to cdp.ports in GhostHandConfig if intentional.",
        )
    return p


def validate_cdp_ws_url(ws_url: str, *, allowed_ports: Sequence[int] | None = None) -> str:
    cleaned = ws_url.strip()
    parsed = urllib.parse.urlsplit(cleaned)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "ws" or host not in _LOOPBACK_HOSTS:
        raise CDPError(
            f"Blocked non-loopback CDP WebSocket URL '{cleaned}'",
            hint="CDP connections are restricted to ws://127.0.0.1:<port>/devtools/... or ws://localhost:<port>/devtools/...",
        )
    if parsed.port is None:
        raise CDPError(f"CDP WebSocket URL '{cleaned}' must specify an explicit port")
    validate_cdp_port(parsed.port, allowed_ports=allowed_ports)
    if not parsed.path.startswith("/devtools/") or ".." in parsed.path:
        raise CDPError(
            f"Invalid CDP DevTools WebSocket path in '{cleaned}'",
            hint="Expected path starting with '/devtools/'.",
        )
    return cleaned


def validate_cdp_target_id(target_id: str) -> str:
    tid = target_id.strip()
    if not _TARGET_ID_RE.fullmatch(tid) or ".." in tid:
        raise CDPError(f"Invalid CDP target_id '{target_id}'")
    return tid


def validate_cdp_navigation_url(url: str) -> str:
    cleaned = url.strip()
    if not cleaned or any(ord(c) < 32 for c in cleaned):
        raise CDPError("Empty or malformed navigation URL")
    low = cleaned.lower()
    if low == "about:blank":
        return cleaned
    parsed = urllib.parse.urlsplit(cleaned)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise CDPError(
            f"Blocked unsafe CDP navigation URL '{cleaned}'",
            hint="Only http://, https://, and about:blank URLs are allowed in CDP navigation.",
        )
    return cleaned


async def send_cdp_command(
    ws: Any,
    req_id: int,
    method: str,
    params: dict[str, Any] | None = None,
    *,
    timeout_s: float = 3.0,
) -> dict[str, Any]:
    """Send a JSON-RPC command over an open CDP WebSocket and await its matching id response."""
    await ws.send(json.dumps({"id": req_id, "method": method, "params": params or {}}))
    deadline = asyncio.get_running_loop().time() + timeout_s
    while True:
        remaining = deadline - asyncio.get_running_loop().time()
        if remaining <= 0:
            raise CDPError(f"CDP command '{method}' timed out after {timeout_s}s")
        raw = await asyncio.wait_for(ws.recv(), timeout=remaining)
        msg = json.loads(raw)
        if msg.get("id") == req_id:
            if "error" in msg:
                raise CDPError(f"CDP error on {method}: {msg['error']}")
            return dict(msg.get("result") or {})

_INTERACTIVE_AX_ROLES = frozenset(
    {
        "button",
        "link",
        "textbox",
        "searchbox",
        "combobox",
        "checkbox",
        "radio",
        "menuitem",
        "tab",
        "slider",
        "spinbutton",
        "switch",
        "option",
        "heading",
    }
)


def parse_cdp_ax_tree(nodes: list[dict[str, Any]], *, max_nodes: int = 150) -> list[CDPAXNode]:
    """Parse raw CDP Accessibility.getFullAXTree nodes into compact CDPAXNode records."""
    parsed: list[CDPAXNode] = []
    for raw in nodes:
        if len(parsed) >= max_nodes:
            break
        if raw.get("ignored"):
            continue
        role_obj = raw.get("role") or {}
        role = str(role_obj.get("value") or "").lower()
        name_obj = raw.get("name") or {}
        name = str(name_obj.get("value") or "").strip()
        val_obj = raw.get("value") or {}
        value = str(val_obj.get("value")) if val_obj.get("value") is not None else None

        if role not in _INTERACTIVE_AX_ROLES and not name:
            continue
        if role in ("none", "generic", "inlinetextbox") and not name:
            continue

        props = {
            str(p.get("name")): p.get("value", {}).get("value")
            for p in (raw.get("properties") or [])
            if isinstance(p, dict)
        }
        parsed.append(
            CDPAXNode(
                node_id=str(raw.get("nodeId") or ""),
                role=role,
                name=name[:200],
                value=value[:200] if value is not None else None,
                backend_dom_node_id=raw.get("backendDOMNodeId"),
                focusable=bool(props.get("focusable", False)),
                disabled=bool(props.get("disabled", False)),
            )
        )
    return parsed


class CDPClient:
    """Short-lived or pooled async WebSocket client for Chrome DevTools Protocol."""

    def __init__(
        self,
        ws_url: str,
        *,
        timeout_s: float = 3.0,
        allowed_ports: Sequence[int] | None = None,
    ) -> None:
        self.ws_url = validate_cdp_ws_url(ws_url, allowed_ports=allowed_ports)
        self.timeout_s = timeout_s
        self._msg_id = 0

    async def _send(self, ws: Any, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self._msg_id += 1
        return await send_cdp_command(
            ws, self._msg_id, method, params, timeout_s=self.timeout_s
        )

    async def get_ax_tree(self, *, max_nodes: int = 150) -> list[CDPAXNode]:
        async with websockets.connect(self.ws_url, open_timeout=self.timeout_s) as ws:
            await self._send(ws, "Accessibility.enable")
            res = await self._send(ws, "Accessibility.getFullAXTree")
            return parse_cdp_ax_tree(res.get("nodes") or [], max_nodes=max_nodes)

    async def evaluate_js(self, expression: str) -> Any:
        async with websockets.connect(self.ws_url, open_timeout=self.timeout_s) as ws:
            await self._send(ws, "Runtime.enable")
            res = await self._send(
                ws,
                "Runtime.evaluate",
                {
                    "expression": expression,
                    "returnByValue": True,
                    "awaitPromise": True,
                },
            )
            if "exceptionDetails" in res:
                raise CDPError(f"JS exception: {res['exceptionDetails']}")
            return (res.get("result") or {}).get("value")

    async def navigate(self, url: str) -> dict[str, Any]:
        safe_url = validate_cdp_navigation_url(url)
        async with websockets.connect(self.ws_url, open_timeout=self.timeout_s) as ws:
            await self._send(ws, "Page.enable")
            return await self._send(ws, "Page.navigate", {"url": safe_url})

    async def click_selector(self, selector: str) -> dict[str, Any]:
        js = (
            "(() => {"
            f"const el = document.querySelector({json.dumps(selector)});"
            "if (!el) return {ok: false, reason: 'selector_not_found'};"
            "el.scrollIntoView({block: 'center', inline: 'center'});"
            "const r = el.getBoundingClientRect();"
            "el.click();"
            "return {ok: true, tag: el.tagName, text: (el.innerText || '').slice(0, 80), x: r.left + r.width/2, y: r.top + r.height/2};"
            "})()"
        )
        res = await self.evaluate_js(js)
        if not isinstance(res, dict) or not res.get("ok"):
            raise CDPError(f"CDP click failed for selector '{selector}': {res}")
        return res

    async def fill_selector(self, selector: str, text: str, *, submit: bool = False) -> dict[str, Any]:
        js = (
            "(() => {"
            f"const el = document.querySelector({json.dumps(selector)});"
            "if (!el) return {ok: false, reason: 'selector_not_found'};"
            "el.focus();"
            f"const val = {json.dumps(text)};"
            "const proto = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value') "
            "|| Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value');"
            "if (proto && proto.set && (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement)) {"
            "  proto.set.call(el, val);"
            "} else { el.value = val; }"
            "el.dispatchEvent(new Event('input', {bubbles: true}));"
            "el.dispatchEvent(new Event('change', {bubbles: true}));"
            f"if ({'true' if submit else 'false'} && el.form) el.form.requestSubmit();"
            "return {ok: true, tag: el.tagName};"
            "})()"
        )
        res = await self.evaluate_js(js)
        if not isinstance(res, dict) or not res.get("ok"):
            raise CDPError(f"CDP fill failed for selector '{selector}': {res}")
        return res
