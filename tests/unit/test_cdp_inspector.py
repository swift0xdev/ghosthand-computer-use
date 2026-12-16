"""Unit tests for CDP Shadow-DOM query builder and diagnostics models."""

from __future__ import annotations

from ghosthand.cdp import (
    CDPConsoleEntry,
    CDPDiagnosticsReport,
    CDPNetworkEvent,
    build_shadow_dom_query_js,
)


def test_shadow_dom_query_builder_modes() -> None:
    plain = build_shadow_dom_query_js("#submit-btn", pierce_shadow=False)
    assert plain.startswith("document.querySelector")

    deep = build_shadow_dom_query_js("app-shell >>> button.primary", pierce_shadow=True)
    assert "shadowRoot" in deep
    assert ">>>" in deep


def test_cdp_diagnostics_report_model() -> None:
    report = CDPDiagnosticsReport(
        ws_url="ws://127.0.0.1:9222/devtools/page/1",
        console_entries=(
            CDPConsoleEntry(level="error", text="Uncaught TypeError", source="console"),
        ),
        console_errors=1,
        network_events=(
            CDPNetworkEvent(request_id="1", url="https://example.com/api", method="GET", status=500),
        ),
        failed_requests=1,
    )
    assert report.console_errors == 1
    assert report.failed_requests == 1
