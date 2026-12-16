"""Built-in Starlette ASGI Web Studio backend (REST + WebSocket telemetry with CSRF & DNS-rebinding guards)."""

from __future__ import annotations

import asyncio
import hmac
import json
import re
from typing import Any
from collections.abc import Mapping
import urllib.parse

from starlette.applications import Starlette
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocket, WebSocketDisconnect

from ghosthand import __version__
from ghosthand.apps import create_default_registry
from ghosthand.dashboard.studio import STUDIO_HTML
from ghosthand.session import compute_session_stats, load_session_events, verify_session_chain
from ghosthand.win32.windows import enumerate_windows
from ghosthand.workflows import WorkflowEngine, WorkflowStep

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "[::1]", "testserver"})
_SIMPLE_CSRF_CONTENT_TYPES = (
    "text/plain",
    "application/x-www-form-urlencoded",
    "multipart/form-data",
)
_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,96}$")


def _extract_hostname(host_header: str) -> str:
    h = host_header.strip().lower()
    if not h:
        return ""
    if h.startswith("["):
        end = h.find("]")
        return h[: end + 1] if end != -1 else h
    return h.split(":", 1)[0]


def _origin_matches_host(origin: str, host_header: str) -> bool:
    if not origin or origin.strip().lower() == "null":
        return False
    parsed = urllib.parse.urlsplit(origin.strip())
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        return False
    return parsed.netloc.strip().lower() == host_header.strip().lower()


def _verify_bearer_token(
    expected_token: str | None,
    headers: Mapping[str, str],
    query_token: str | None = None,
) -> bool:
    if not expected_token:
        return True
    candidate = ""
    auth = headers.get("authorization") or ""
    if auth.lower().startswith("bearer "):
        candidate = auth[7:].strip()
    elif tok_hdr := headers.get("x-ghosthand-token"):
        candidate = tok_hdr.strip()
    elif query_token:
        candidate = query_token.strip()
    if not candidate:
        return False
    return hmac.compare_digest(candidate.encode("utf-8"), expected_token.encode("utf-8"))


def create_dashboard_app(runtime: Any) -> Starlette:
    """Create the GhostHand Web Studio Starlette ASGI app with loopback/Origin/CSRF/token security."""
    registry = create_default_registry()

    class _StudioSecurityMiddleware(BaseHTTPMiddleware):
        async def dispatch(self, request: Request, call_next: Any) -> Response:
            host_raw = (request.headers.get("host") or "").strip().lower()
            hostname = _extract_hostname(host_raw)
            expected_tok: str | None = getattr(runtime.config, "dashboard_token", None)

            # 1. Anti-DNS-rebinding: require loopback Host unless authenticated via dashboard_token
            if not expected_tok and hostname not in _LOOPBACK_HOSTS:
                return JSONResponse(
                    {
                        "ok": False,
                        "error": "forbidden_host",
                        "message": "Non-loopback Host header rejected (DNS-rebinding protection).",
                    },
                    status_code=403,
                )

            # 2. Cross-site Fetch Metadata & Origin check
            sec_site = (request.headers.get("sec-fetch-site") or "").strip().lower()
            if sec_site in ("cross-site", "same-site"):
                return JSONResponse(
                    {"ok": False, "error": "csrf_blocked", "message": "Cross-site request blocked."},
                    status_code=403,
                )

            origin = (request.headers.get("origin") or "").strip()
            if origin and not _origin_matches_host(origin, host_raw):
                return JSONResponse(
                    {"ok": False, "error": "csrf_blocked", "message": "Cross-origin request blocked."},
                    status_code=403,
                )

            # 3. State-mutating POST/PUT/DELETE CSRF protection
            if request.method in ("POST", "PUT", "PATCH", "DELETE"):
                ctype = (request.headers.get("content-type") or "").strip().lower()
                if any(ctype.startswith(bad) for bad in _SIMPLE_CSRF_CONTENT_TYPES):
                    return JSONResponse(
                        {
                            "ok": False,
                            "error": "csrf_blocked",
                            "message": "Form/simple Content-Type rejected on state-changing endpoint.",
                        },
                        status_code=403,
                    )
                if origin and (
                    request.headers.get("x-ghosthand-request") != "1"
                    or not ctype.startswith("application/json")
                ):
                    return JSONResponse(
                        {
                            "ok": False,
                            "error": "csrf_blocked",
                            "message": "Missing X-GhostHand-Request header or application/json Content-Type.",
                        },
                        status_code=403,
                    )

            # 4. Bearer / X-GhostHand-Token check on API routes when dashboard_token is configured
            if expected_tok and request.url.path.startswith("/api/"):
                if not _verify_bearer_token(expected_tok, request.headers):
                    return JSONResponse(
                        {"ok": False, "error": "unauthorized", "message": "Valid dashboard token required."},
                        status_code=401,
                    )

            resp = await call_next(request)
            resp.headers["X-Frame-Options"] = "DENY"
            resp.headers["X-Content-Type-Options"] = "nosniff"
            resp.headers["Referrer-Policy"] = "no-referrer"
            return resp

    def _status_payload() -> dict[str, Any]:
        latest = runtime.store.latest()
        return {
            "ok": True,
            "version": __version__,
            "profile": runtime.config.profile,
            "latest_state_id": latest.state_id if latest else None,
            "state_history": runtime.store.history_ids(),
            "killswitch_tripped": runtime.killswitch.is_tripped,
            "killswitch_reason": runtime.killswitch.reason,
            "win_event_monitor_running": runtime.events.is_running,
            "hud_running": runtime.hud.is_running,
        }

    async def index(_req: Request) -> HTMLResponse:
        return HTMLResponse(STUDIO_HTML)

    async def api_status(_req: Request) -> JSONResponse:
        return JSONResponse(_status_payload())

    async def api_windows(_req: Request) -> JSONResponse:
        raw_wins = await asyncio.to_thread(enumerate_windows, desktop_bridge=runtime.vdb)
        wins = [w.model_dump() for w in raw_wins]
        return JSONResponse({"ok": True, "count": len(wins), "windows": wins})

    async def api_state_latest(_req: Request) -> JSONResponse:
        snap = runtime.store.latest()
        if snap is None:
            return JSONResponse({"ok": False, "message": "No observation recorded yet."})
        return JSONResponse({"ok": True, "state": snap.model_dump()})

    async def api_observe(req: Request) -> JSONResponse:
        body: dict[str, Any] = {}
        try:
            raw = await req.body()
            if raw:
                body = json.loads(raw)
        except Exception:
            body = {}
        try:
            snap = await asyncio.to_thread(
                runtime.observer.observe,
                hwnd=body.get("hwnd"),
                include_screenshot=bool(body.get("include_screenshot", True)),
                include_som=bool(body.get("include_som", True)),
                include_ocr=bool(body.get("include_ocr", False)),
            )
            return JSONResponse({"ok": True, **snap.model_dump()})
        except Exception as exc:
            return JSONResponse({"ok": False, "message": str(exc)}, status_code=500)

    async def api_policy(req: Request) -> JSONResponse:
        if req.method == "POST":
            body = json.loads(await req.body() or b"{}")
            if "block_destructive_shortcuts" in body:
                runtime.policy.config.block_destructive_shortcuts = bool(
                    body["block_destructive_shortcuts"]
                )
            runtime.policy.update_scope(
                allowed_processes=body.get("allowed_processes"),
                allowed_hwnds=body.get("allowed_hwnds"),
                allowed_region=tuple(body["allowed_region"])
                if body.get("allowed_region")
                else None,
                dry_run=body.get("dry_run"),
                from_mcp=False,
            )
        return JSONResponse(
            {
                "ok": True,
                "killswitch_tripped": runtime.killswitch.is_tripped,
                "policy": runtime.policy.config.model_dump(),
            }
        )

    async def api_session(_req: Request) -> JSONResponse:
        events = await asyncio.to_thread(runtime.recorder.tail, 100)
        stats = compute_session_stats(events)
        return JSONResponse(
            {
                "ok": True,
                "session_id": runtime.recorder.session_id,
                "stats": {
                    "total_events": stats.total_events,
                    "success_count": stats.success_count,
                    "failure_count": stats.failure_count,
                    "avg_elapsed_ms": stats.avg_elapsed_ms,
                },
                "events": [e.model_dump() for e in events],
            }
        )

    async def api_sessions(_req: Request) -> JSONResponse:
        sess_dir = runtime.recorder.directory
        items: list[dict[str, Any]] = []
        if sess_dir.exists():
            for p in sorted(sess_dir.glob("*.jsonl"), key=lambda x: x.stat().st_mtime, reverse=True):
                items.append(
                    {
                        "id": p.stem,
                        "path": str(p),
                        "size_bytes": p.stat().st_size,
                    }
                )
        return JSONResponse({"ok": True, "sessions": items[:50]})

    async def api_session_detail(req: Request) -> JSONResponse:
        sid = str(req.path_params["session_id"]).strip()
        if not _SESSION_ID_RE.fullmatch(sid):
            return JSONResponse(
                {"ok": False, "error": "invalid_session_id", "message": "Invalid session ID format."},
                status_code=400,
            )
        base_dir = runtime.recorder.directory.resolve()
        target = (base_dir / f"{sid}.jsonl").resolve()
        if target.parent != base_dir:
            return JSONResponse(
                {"ok": False, "error": "invalid_session_id", "message": "Path traversal rejected."},
                status_code=400,
            )
        events = await asyncio.to_thread(load_session_events, target)
        chain = await asyncio.to_thread(
            verify_session_chain, target, signing_key=runtime.config.session.signing_key
        )
        stats = compute_session_stats(events)
        return JSONResponse(
            {
                "ok": True,
                "session_id": sid,
                "chain_valid": chain.valid,
                "chain_reason": chain.reason,
                "stats": {
                    "total_events": stats.total_events,
                    "success_count": stats.success_count,
                    "failure_count": stats.failure_count,
                    "avg_elapsed_ms": stats.avg_elapsed_ms,
                },
                "events": [e.model_dump() for e in events],
            }
        )

    async def api_hud_toggle(req: Request) -> JSONResponse:
        body = json.loads(await req.body() or b"{}")
        enabled = bool(body.get("enabled", True))
        if enabled:
            started = runtime.hud.start()
            return JSONResponse({"ok": started, "running": runtime.hud.is_running})
        runtime.hud.stop()
        return JSONResponse({"ok": True, "running": runtime.hud.is_running})

    async def api_drivers(_req: Request) -> JSONResponse:
        return JSONResponse({"ok": True, "drivers": registry.list_drivers()})

    async def api_workflow_run(req: Request) -> JSONResponse:
        try:
            body = json.loads(await req.body() or b"{}")
            steps = [WorkflowStep.model_validate(s) for s in (body.get("steps") or [])]
            wf = WorkflowEngine(runtime)
            res = await asyncio.to_thread(wf.run, steps)
            return JSONResponse(res.model_dump())
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    async def api_reset_killswitch(_req: Request) -> JSONResponse:
        runtime.killswitch.reset(from_mcp=False, allow_hardware_reset=True)
        runtime.guardian.resume()
        return JSONResponse({"ok": True, "killswitch_tripped": False})

    async def ws_live(websocket: WebSocket) -> None:
        host_raw = (websocket.headers.get("host") or "").strip().lower()
        hostname = _extract_hostname(host_raw)
        expected_tok: str | None = getattr(runtime.config, "dashboard_token", None)
        origin = (websocket.headers.get("origin") or "").strip()
        sec_site = (websocket.headers.get("sec-fetch-site") or "").strip().lower()

        if not expected_tok and hostname not in _LOOPBACK_HOSTS:
            await websocket.close(code=1008)
            return
        if sec_site in ("cross-site", "same-site"):
            await websocket.close(code=1008)
            return
        if origin and not _origin_matches_host(origin, host_raw):
            await websocket.close(code=1008)
            return
        if expected_tok and not _verify_bearer_token(
            expected_tok, websocket.headers, websocket.query_params.get("token")
        ):
            await websocket.close(code=1008)
            return

        await websocket.accept()
        try:
            while True:
                await websocket.send_json(_status_payload())
                await asyncio.sleep(1.5)
        except WebSocketDisconnect:
            return
        except Exception:
            return

    app = Starlette(
        routes=[
            Route("/", index),
            Route("/api/status", api_status),
            Route("/api/windows", api_windows),
            Route("/api/state/latest", api_state_latest),
            Route("/api/observe", api_observe, methods=["POST"]),
            Route("/api/policy", api_policy, methods=["GET", "POST"]),
            Route("/api/session", api_session),
            Route("/api/sessions", api_sessions),
            Route("/api/sessions/{session_id}", api_session_detail),
            Route("/api/hud/toggle", api_hud_toggle, methods=["POST"]),
            Route("/api/drivers", api_drivers),
            Route("/api/workflow/run", api_workflow_run, methods=["POST"]),
            Route("/api/killswitch/reset", api_reset_killswitch, methods=["POST"]),
            WebSocketRoute("/ws/live", ws_live),
        ]
    )
    app.add_middleware(_StudioSecurityMiddleware)
    return app
