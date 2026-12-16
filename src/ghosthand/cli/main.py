"""Typer CLI entrypoint for `ghosthand`."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Literal

import typer
from rich.console import Console
from rich.table import Table

from ghosthand import __version__
from ghosthand.cli.benchmark import run_benchmarks
from ghosthand.cli.doctor import run_diagnostics
from ghosthand.cli.harnesses import configure_harnesses, get_supported_harnesses
from ghosthand.config import GhostHandConfig
from ghosthand.dashboard import create_dashboard_app
from ghosthand.mcp.server import GhostHandRuntime, serve
from ghosthand.policy import apply_policy_preset, list_policy_presets
from ghosthand.session import generate_html_replay, verify_session_chain
from ghosthand.skills_registry import (
    get_skill_install_targets,
    install_bundled_skills,
    list_bundled_skills,
)

app = typer.Typer(
    name="ghosthand",
    help="GhostHand — Native Windows 10/11 Computer-Use MCP server for Antigravity (agy), OpenCode (opencode-cli), Claude Code (claude), ZCode, Freebuff, Cursor, Codex, and any MCP client.",
    no_args_is_help=True,
)
console = Console(stderr=True)
stdout_console = Console()


@app.command("version")
def version_cmd() -> None:
    """Print GhostHand version."""
    typer.echo(f"ghosthand-computer-use {__version__}")


@app.command("serve")
def serve_cmd(
    transport: Literal["stdio", "streamable-http"] = typer.Option(
        "stdio", "--transport", "-t", help="MCP transport protocol."
    ),
    profile: Literal["compact", "full"] = typer.Option(
        "full", "--profile", "-p", help="Tool profile: compact (11 tools) or full (44 tools)."
    ),
    host: str = typer.Option("127.0.0.1", "--host", help="Bind host for streamable-http."),
    port: int = typer.Option(8765, "--port", help="Bind port for streamable-http."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Log actions without injecting Win32 input."),
    policy_preset: str | None = typer.Option(
        None,
        "--policy-preset",
        help="Named safety preset (observer-only, browser-only, ide-only, office-safe, unrestricted-local).",
    ),
    capture_backend: Literal["auto", "wgc", "mss", "print_window"] | None = typer.Option(
        None, "--capture-backend", help="Preferred screen/window capture backend."
    ),
    allowed_process: list[str] | None = typer.Option(
        None, "--allow-process", help="Restrict automation to specified process name(s)."
    ),
) -> None:
    """Start the GhostHand MCP server."""
    cfg = GhostHandConfig.from_env()
    if policy_preset:
        apply_policy_preset(cfg, policy_preset)
    cfg.transport = transport
    cfg.profile = profile
    cfg.host = host
    cfg.port = port
    if capture_backend:
        cfg.capture.backend = capture_backend
    if dry_run:
        cfg.policy.dry_run = True
    if allowed_process:
        cfg.policy.allowed_processes = [p.strip().lower() for p in allowed_process if p.strip()]
    serve(cfg)


@app.command("init")
def init_cmd(
    target: list[str] = typer.Option(
        ["detected"],
        "--target",
        "-T",
        help="Harness IDs or aliases (antigravity/agy, opencode/opencode-cli, claude-code/claude, zcode, freebuff, claude-desktop, cursor, windsurf, cline, codex, zed, detected, all).",
    ),
    profile: Literal["compact", "full"] = typer.Option(
        "full", "--profile", "-p", help="Tool profile written into harness config."
    ),
    mode: Literal["python", "uvx", "npx", "exe"] = typer.Option(
        "python", "--mode", "-m", help="Launch command style written into harness config."
    ),
    dry_run: bool = typer.Option(False, "--dry-run", help="Preview changes without modifying files."),
    with_skills: bool = typer.Option(
        True,
        "--with-skills/--no-skills",
        help="Also install GhostHand's 4 bundled Agent Skills into matching harness skill directories (~/.agents/skills, ~/.gemini/config/skills, ~/.claude/skills, ~/.config/opencode/skills, ~/.zcode/skills, etc.).",
    ),
    list_targets: bool = typer.Option(False, "--list", help="List supported AI harnesses and paths."),
) -> None:
    """Auto-configure MCP harnesses (Antigravity/agy, OpenCode, Claude Code, ZCode, Freebuff, Cursor, Codex, etc.)."""
    if list_targets:
        table = Table(title="Supported MCP Harnesses")
        table.add_column("ID", style="cyan")
        table.add_column("Harness", style="bold")
        table.add_column("Format")
        table.add_column("Config Path")
        table.add_column("Exists")
        for spec in get_supported_harnesses():
            table.add_row(
                spec.id,
                spec.display_name,
                spec.fmt,
                str(spec.config_path),
                "yes" if spec.config_path.exists() else "no",
            )
        stdout_console.print(table)
        return

    results = configure_harnesses(
        target, profile=profile, mode=mode, dry_run=dry_run
    )
    table = Table(title="GhostHand Harness Configuration" + (" (Dry Run)" if dry_run else ""))
    table.add_column("Harness", style="cyan")
    table.add_column("Config File")
    table.add_column("Status", style="green")
    for item in results:
        table.add_row(
            item["harness"],
            item["path"],
            "written" if item["written"] else "preview",
        )
    stdout_console.print(table)

    if with_skills:
        skill_targets: list[str] = ["agents"]
        supported_skill_roots = get_skill_install_targets()
        harness_to_skill = {
            "antigravity": "antigravity",
            "opencode": "opencode",
            "claude-code": "claude",
            "zcode": "zcode",
            "cursor": "cursor",
            "codex": "codex",
        }
        for item in results:
            mapped = harness_to_skill.get(str(item["harness"]))
            if mapped and mapped in supported_skill_roots and mapped not in skill_targets:
                skill_targets.append(mapped)
        if "antigravity" not in skill_targets and (Path.home() / ".gemini").exists():
            skill_targets.append("antigravity")
        skill_res = install_bundled_skills(targets=skill_targets, dry_run=dry_run)
        s_table = Table(title="GhostHand Bundled Skills" + (" (Dry Run)" if dry_run else ""))
        s_table.add_column("Target", style="cyan")
        s_table.add_column("Skill", style="bold")
        s_table.add_column("Path")
        s_table.add_column("Status", style="green")
        for s_item in skill_res:
            s_table.add_row(
                str(s_item["target"]),
                str(s_item["skill"]),
                str(s_item["path"]),
                "installed" if s_item["written"] else "preview",
            )
        stdout_console.print(s_table)


@app.command("doctor")
def doctor_cmd(
    as_json: bool = typer.Option(False, "--json", help="Output diagnostics as JSON."),
) -> None:
    """Run live Windows diagnostics across DPI, Capture, COM UIA, WinRT OCR, CDP, and Virtual Desktops."""
    checks = run_diagnostics()
    if as_json:
        typer.echo(
            json.dumps(
                [
                    {
                        "subsystem": c.subsystem,
                        "status": c.status,
                        "latency_ms": c.latency_ms,
                        "summary": c.summary,
                    }
                    for c in checks
                ],
                indent=2,
            )
        )
        return

    table = Table(title=f"GhostHand Diagnostics (v{__version__})")
    table.add_column("Subsystem", style="bold")
    table.add_column("Status")
    table.add_column("Latency")
    table.add_column("Details")
    for c in checks:
        color = "green" if c.status == "OK" else ("yellow" if c.status == "WARN" else "red")
        table.add_row(
            c.subsystem,
            f"[{color}]{c.status}[/{color}]",
            f"{c.latency_ms:.1f} ms",
            c.summary,
        )
    stdout_console.print(table)


@app.command("inspect")
def inspect_cmd(
    hwnd: int | None = typer.Option(None, "--hwnd", help="Target window HWND."),
    include_ocr: bool = typer.Option(False, "--ocr", help="Run WinRT OCR as part of inspection."),
    include_cdp: bool = typer.Option(False, "--cdp", help="Include CDP targets/AXTree."),
) -> None:
    """Capture a one-shot state-scoped observation and print pruned UIA tree + metadata."""
    rt = GhostHandRuntime.create()
    try:
        snap = rt.observer.observe(
            hwnd=hwnd,
            include_screenshot=False,
            include_ocr=include_ocr,
            include_cdp=include_cdp,
        )
        typer.echo(
            json.dumps(
                {
                    "state_id": snap.state_id,
                    "foreground": snap.foreground_window.title if snap.foreground_window else None,
                    "elements_count": len(snap.elements),
                    "uia_ms": snap.uia_ms,
                    "tree": snap.tree_text,
                    "ocr_text": snap.ocr.text if snap.ocr else None,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    finally:
        rt.stop_background()


@app.command("replay")
def replay_cmd(
    session_file: Path = typer.Argument(..., exists=True, help="Path to a GhostHand .jsonl session file."),
    output: Path | None = typer.Option(None, "--output", "-o", help="Output HTML path."),
) -> None:
    """Generate a self-contained HTML replay timeline from a GhostHand JSONL session log."""
    out = generate_html_replay(session_file, output_html=output)
    stdout_console.print(f"[green]HTML replay generated:[/green] {out}")


@app.command("overlay")
def overlay_cmd(
    seconds: int = typer.Option(10, "--seconds", "-s", help="Duration to show live debug HUD."),
    theme: Literal["arctic_frost", "neon_cyan", "obsidian_pulse"] = typer.Option(
        "arctic_frost", "--theme", help="VisualFX overlay theme."
    ),
    som: bool = typer.Option(False, "--som", help="Also display Set-of-Mark bounding boxes."),
) -> None:
    """Launch GhostHand's live 60 FPS Arctic Frost & Obsidian-Cyan VisualFX overlay."""
    cfg = GhostHandConfig.from_env()
    cfg.visual_fx.theme = theme
    rt = GhostHandRuntime.create(cfg)
    try:
        started_fx = rt.visual_fx.start()
        if som:
            snap = rt.observer.observe(include_screenshot=False)
            if rt.hud.start():
                rt.hud.update(
                    elements=snap.elements,
                    status_text=f"GhostHand Live HUD | {len(snap.elements)} elements",
                )
        if not started_fx and not rt.hud.is_running:
            console.print("[red]Failed to create Win32 overlay window (requires interactive Default desktop).[/red]")
            raise typer.Exit(1)
        stdout_console.print(f"GhostHand VisualFX ({theme}) active for {seconds}s (click STOP on top HUD or double-tap Esc to exit)...")
        deadline = time.perf_counter() + max(1, seconds)
        while time.perf_counter() < deadline:
            if rt.killswitch.is_tripped or (started_fx and not rt.visual_fx.is_running):
                stdout_console.print("[yellow]GhostHand overlay stopped by user.[/yellow]")
                break
            time.sleep(0.1)
    finally:
        rt.stop_background()


@app.command("benchmark")
def benchmark_cmd(
    iterations: int = typer.Option(3, "--iterations", "-n", help="Iterations per benchmark."),
    markdown: bool = typer.Option(False, "--markdown", help="Output GitHub-ready Markdown table."),
) -> None:
    """Benchmark native Windows capture, UIA, SoM, diff, encoding, and OCR latencies."""
    rows = run_benchmarks(iterations=iterations)
    if markdown:
        lines = [
            "| Operation | Median (ms) | Min (ms) | Max (ms) | Notes |",
            "|---|---:|---:|---:|---|",
        ]
        for r in rows:
            lines.append(
                f"| `{r.operation}` | {r.median_ms:.2f} | {r.min_ms:.2f} | {r.max_ms:.2f} | {r.note} |"
            )
        typer.echo("\n".join(lines))
        return

    table = Table(title=f"GhostHand Benchmarks ({iterations} iterations)")
    table.add_column("Operation", style="cyan")
    table.add_column("Median", justify="right", style="green")
    table.add_column("Min", justify="right")
    table.add_column("Max", justify="right")
    table.add_column("Notes")
    for r in rows:
        table.add_row(
            r.operation,
            f"{r.median_ms:.2f} ms",
            f"{r.min_ms:.2f} ms",
            f"{r.max_ms:.2f} ms",
            r.note,
        )
    stdout_console.print(table)


@app.command("dashboard")
def dashboard_cmd(
    host: str = typer.Option("127.0.0.1", "--host", help="Dashboard bind host."),
    port: int = typer.Option(8770, "--port", help="Dashboard bind port."),
    token: str | None = typer.Option(
        None,
        "--token",
        envvar="GHOSTHAND_DASHBOARD_TOKEN",
        help="Bearer token required for API/WS access (mandatory for non-loopback --host).",
    ),
    policy_preset: str | None = typer.Option(
        None, "--policy-preset", help="Apply a named GhostHand safety policy preset."
    ),
) -> None:
    """Start the local GhostHand web inspection & kill-switch dashboard."""
    import uvicorn

    cfg = GhostHandConfig.from_env()
    if policy_preset:
        apply_policy_preset(cfg, policy_preset)
    if token:
        cfg.dashboard_token = token.strip()
    if host.strip().lower() not in ("127.0.0.1", "localhost", "::1") and not cfg.dashboard_token:
        console.print(
            "[red]Refusing to bind GhostHand Studio to a non-loopback address without --token / GHOSTHAND_DASHBOARD_TOKEN.[/red]"
        )
        raise typer.Exit(1)

    rt = GhostHandRuntime.create(cfg)
    rt.start_background()
    try:
        web_app = create_dashboard_app(rt)
        stdout_console.print(f"GhostHand Studio listening on http://{host}:{port}")
        uvicorn.run(web_app, host=host, port=port, log_level="warning")
    finally:
        rt.stop_background()


@app.command("eval")
def eval_cmd(
    markdown: bool = typer.Option(False, "--markdown", help="Output scorecard as Markdown."),
    as_json: bool = typer.Option(False, "--json", help="Output scorecard as JSON."),
) -> None:
    """Run GhostHand's deterministic 20-case Windows Computer-Use evaluation suite."""
    from ghosthand.evals import run_eval_suite

    scorecard = run_eval_suite()
    if as_json:
        typer.echo(scorecard.model_dump_json(indent=2))
        return
    if markdown:
        lines = [
            f"### GhostHand Eval Scorecard: **{scorecard.passed_cases}/{scorecard.total_cases} ({scorecard.score_percent}%)** in {scorecard.total_elapsed_ms:.1f} ms",
            "",
            "| Case | Category | Status | Latency (ms) | Details |",
            "|---|---|---|---:|---|",
        ]
        for c in scorecard.cases:
            st = "PASS" if c.passed else "FAIL"
            lines.append(f"| `{c.case_id}` | {c.category} | {st} | {c.elapsed_ms:.2f} | {c.details} |")
        typer.echo("\n".join(lines))
        return

    table = Table(
        title=f"GhostHand Eval Suite — {scorecard.passed_cases}/{scorecard.total_cases} ({scorecard.score_percent}%)"
    )
    table.add_column("Case", style="cyan")
    table.add_column("Category")
    table.add_column("Status")
    table.add_column("Latency", justify="right")
    table.add_column("Details")
    for c in scorecard.cases:
        color = "green" if c.passed else "red"
        table.add_row(
            c.case_id,
            c.category,
            f"[{color}]{'PASS' if c.passed else 'FAIL'}[/{color}]",
            f"{c.elapsed_ms:.2f} ms",
            c.details,
        )
    stdout_console.print(table)
    if scorecard.passed_cases != scorecard.total_cases:
        raise typer.Exit(1)


@app.command("export-config")
def export_config_cmd(
    output: Path = typer.Option(
        Path.home() / ".ghosthand" / "config.json",
        "--output",
        "-o",
        help="Destination path for GhostHand JSON configuration.",
    ),
    overwrite: bool = typer.Option(False, "--overwrite", help="Overwrite existing file."),
) -> None:
    """Write a documented default GhostHand configuration file to disk."""
    if output.exists() and not overwrite:
        console.print(f"[yellow]Config already exists at {output}. Use --overwrite to replace.[/yellow]")
        raise typer.Exit(1)
    cfg = GhostHandConfig()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(cfg.model_dump_json(indent=2) + "\n", encoding="utf-8")
    stdout_console.print(f"[green]Exported default GhostHand config to:[/green] {output}")


@app.command("verify-session")
def verify_session_cmd(
    session_file: Path = typer.Argument(..., exists=True, help="Path to a GhostHand .jsonl session log."),
    signing_key: str | None = typer.Option(
        None,
        "--signing-key",
        envvar="GHOSTHAND_AUDIT_SIGNING_KEY",
        help="Optional HMAC-SHA256 signing key to verify signed audit receipts.",
    ),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON verification result."),
) -> None:
    """Verify the cryptographic SHA-256 hash chain (and optional HMAC signatures) of a session log."""
    res = verify_session_chain(session_file, signing_key=signing_key)
    payload = {
        "valid": res.valid,
        "total_events": res.total_events,
        "verified_events": res.verified_events,
        "signed_events": res.signed_events,
        "broken_at_seq": res.broken_at_seq,
        "reason": res.reason,
    }
    if as_json:
        typer.echo(json.dumps(payload, indent=2))
    elif res.valid:
        stdout_console.print(f"[green]VERIFIED:[/green] {res.reason} ({session_file.name})")
    else:
        console.print(f"[red]TAMPERED / INVALID:[/red] {res.reason}")
    if not res.valid:
        raise typer.Exit(1)


@app.command("presets")
def presets_cmd() -> None:
    """List built-in GhostHand security policy presets."""
    table = Table(title="GhostHand Security Policy Presets")
    table.add_column("Preset", style="cyan")
    table.add_column("Dry-Run")
    table.add_column("Allowed Processes")
    table.add_column("Description")
    for p in list_policy_presets():
        table.add_row(
            p.name,
            "yes" if p.dry_run else "no",
            ", ".join(p.allowed_processes) or "(all non-blocked)",
            p.description,
        )
    stdout_console.print(table)


@app.command("install-skills")
def install_skills_cmd(
    target: list[str] = typer.Option(
        ["agents", "antigravity"],
        "--target",
        "-T",
        help="Skill directories or aliases: agents, antigravity (agy), opencode (opencode-cli), claude (claude-code/claude-cli), zcode, cursor, codex, all.",
    ),
    dry_run: bool = typer.Option(False, "--dry-run", help="Preview skill installations without writing files."),
    list_only: bool = typer.Option(False, "--list", help="List bundled GhostHand skills and target directories."),
) -> None:
    """Install GhostHand's bundled computer-use Agent Skills (browser mastery, speed & precision, error recovery)."""
    if list_only:
        table = Table(title="Bundled GhostHand Agent Skills")
        table.add_column("Skill", style="cyan")
        table.add_column("Description")
        for sk in list_bundled_skills():
            table.add_row(sk.name, sk.description)
        stdout_console.print(table)
        t_table = Table(title="Supported Skill Install Targets")
        t_table.add_column("Target", style="cyan")
        t_table.add_column("Directory")
        for tid, tpath in get_skill_install_targets().items():
            t_table.add_row(tid, str(tpath))
        stdout_console.print(t_table)
        return

    results = install_bundled_skills(targets=target, dry_run=dry_run)
    table = Table(title="GhostHand Skill Installation" + (" (Dry Run)" if dry_run else ""))
    table.add_column("Target", style="cyan")
    table.add_column("Skill", style="bold")
    table.add_column("Installed Path")
    table.add_column("Status", style="green")
    for item in results:
        table.add_row(
            str(item["target"]),
            str(item["skill"]),
            str(item["path"]),
            "installed" if item["written"] else "preview",
        )
    stdout_console.print(table)
