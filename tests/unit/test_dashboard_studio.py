"""Unit tests for the upgraded GhostHand Web Studio Starlette REST + WebSocket APIs."""

from __future__ import annotations

from pathlib import Path

from starlette.testclient import TestClient

from ghosthand.config import GhostHandConfig
from ghosthand.dashboard import create_dashboard_app
from ghosthand.mcp.tools import GhostHandRuntime


def test_studio_rest_and_websocket_endpoints(tmp_path: Path) -> None:
    cfg = GhostHandConfig()
    cfg.policy.dry_run = True
    cfg.session.directory = tmp_path
    rt = GhostHandRuntime.create(cfg)
    rt.recorder.record(kind="observe", action="observe_desktop", ok=True, elapsed_ms=5.2)
    try:
        app = create_dashboard_app(rt)
        client = TestClient(app)

        assert "GhostHand Studio" in client.get("/").text
        assert len(client.get("/api/drivers").json()["drivers"]) == 5

        pol = client.post(
            "/api/policy",
            json={"dry_run": True, "allowed_processes": ["code.exe"]},
        ).json()
        assert pol["policy"]["allowed_processes"] == ["code.exe"]

        sessions = client.get("/api/sessions").json()["sessions"]
        assert len(sessions) == 1
        detail = client.get(f"/api/sessions/{sessions[0]['id']}").json()
        assert detail["stats"]["total_events"] == 1

        wf = client.post(
            "/api/workflow/run",
            json={"steps": [{"action": "wait_for_idle", "timeout_ms": 200}]},
        ).json()
        assert wf["ok"] is True

        with client.websocket_connect("/ws/live") as ws:
            msg = ws.receive_json()
            assert msg["ok"] is True
            assert "killswitch_tripped" in msg
    finally:
        rt.stop_background()
