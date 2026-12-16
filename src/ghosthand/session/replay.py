"""Session statistics, cryptographic hash-chain receipt verification, and HTML replay generator."""

from __future__ import annotations

import hmac
import html
import json
from dataclasses import dataclass
from pathlib import Path

from ghosthand.session.recorder import (
    GENESIS_HASH,
    SessionEvent,
    compute_event_hash,
    compute_event_signature,
)


@dataclass(frozen=True, slots=True)
class SessionStats:
    total_events: int
    success_count: int
    failure_count: int
    avg_elapsed_ms: float
    total_elapsed_ms: float
    actions_by_kind: dict[str, int]


@dataclass(frozen=True, slots=True)
class ChainVerificationResult:
    valid: bool
    total_events: int
    verified_events: int
    signed_events: int
    broken_at_seq: int | None
    reason: str


def load_session_events(path: Path) -> list[SessionEvent]:
    if not path.exists():
        return []
    events: list[SessionEvent] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        raw = raw.strip()
        if raw:
            events.append(SessionEvent.model_validate_json(raw))
    return events


def verify_session_chain(
    jsonl_path: Path, *, signing_key: str | None = None
) -> ChainVerificationResult:
    """Verify SHA-256 hash chain continuity and optional HMAC-SHA256 signatures across a JSONL session."""
    events = load_session_events(jsonl_path)
    if not events:
        return ChainVerificationResult(True, 0, 0, 0, None, "Empty session log")

    expected_prev = GENESIS_HASH
    verified = 0
    signed = 0
    for idx, ev in enumerate(events, start=1):
        if ev.seq != idx:
            return ChainVerificationResult(
                False,
                len(events),
                verified,
                signed,
                ev.seq,
                f"Sequence gap/reorder at position {idx}: found seq={ev.seq}",
            )
        if not ev.event_hash:
            return ChainVerificationResult(
                False,
                len(events),
                verified,
                signed,
                ev.seq,
                f"Event #{ev.seq} is missing SHA-256 event_hash (legacy or stripped)",
            )
        if ev.prev_hash != expected_prev:
            return ChainVerificationResult(
                False,
                len(events),
                verified,
                signed,
                ev.seq,
                f"Broken hash chain at seq={ev.seq}: prev_hash mismatch",
            )
        recomputed = compute_event_hash(ev)
        if not hmac.compare_digest(ev.event_hash, recomputed):
            return ChainVerificationResult(
                False,
                len(events),
                verified,
                signed,
                ev.seq,
                f"Tampered event payload detected at seq={ev.seq}",
            )
        if signing_key:
            if not ev.signature:
                return ChainVerificationResult(
                    False,
                    len(events),
                    verified,
                    signed,
                    ev.seq,
                    f"Missing HMAC-SHA256 signature at seq={ev.seq}",
                )
            expected_sig = compute_event_signature(ev.event_hash, signing_key)
            if not hmac.compare_digest(ev.signature, expected_sig):
                return ChainVerificationResult(
                    False,
                    len(events),
                    verified,
                    signed,
                    ev.seq,
                    f"Invalid HMAC-SHA256 signature at seq={ev.seq}",
                )
            signed += 1
        elif ev.signature:
            signed += 1

        expected_prev = ev.event_hash
        verified += 1

    return ChainVerificationResult(
        True,
        len(events),
        verified,
        signed,
        None,
        f"Verified {verified} chained event(s)" + (f" ({signed} HMAC-signed)" if signed else ""),
    )


def compute_session_stats(events: list[SessionEvent]) -> SessionStats:
    if not events:
        return SessionStats(0, 0, 0, 0.0, 0.0, {})
    ok_cnt = sum(1 for e in events if e.ok)
    fail_cnt = len(events) - ok_cnt
    total_ms = sum(e.elapsed_ms for e in events)
    by_kind: dict[str, int] = {}
    for e in events:
        by_kind[e.kind] = by_kind.get(e.kind, 0) + 1
    return SessionStats(
        total_events=len(events),
        success_count=ok_cnt,
        failure_count=fail_cnt,
        avg_elapsed_ms=round(total_ms / len(events), 2),
        total_elapsed_ms=round(total_ms, 2),
        actions_by_kind=by_kind,
    )


def generate_html_replay(jsonl_path: Path, output_html: Path | None = None) -> Path:
    events = load_session_events(jsonl_path)
    stats = compute_session_stats(events)
    chain = verify_session_chain(jsonl_path)
    out = output_html or jsonl_path.with_suffix(".html")

    chain_label = "VERIFIED CHAIN" if chain.valid else "CHAIN BROKEN"
    chain_cls = "ok" if chain.valid else "err"

    rows: list[str] = []
    for ev in events:
        badge_cls = "ok" if ev.ok else "err"
        badge_txt = "OK" if ev.ok else "BLOCKED/ERR"
        details_json = html.escape(json.dumps(ev.details, ensure_ascii=False))
        short_hash = html.escape(ev.event_hash[:12] if ev.event_hash else "-")
        rows.append(
            f"<tr>"
            f"<td>#{ev.seq}</td>"
            f"<td><span class='pill {badge_cls}'>{badge_txt}</span></td>"
            f"<td>{html.escape(ev.kind)}</td>"
            f"<td><code>{html.escape(ev.action)}</code></td>"
            f"<td>{html.escape(ev.state_id_before or '-')} &rarr; {html.escape(ev.state_id_after or '-')}</td>"
            f"<td>{ev.elapsed_ms:.1f} ms</td>"
            f"<td><code>{short_hash}</code></td>"
            f"<td>{html.escape(ev.message)}</td>"
            f"<td><code>{details_json}</code></td>"
            f"</tr>"
        )

    doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>GhostHand Session Replay — {html.escape(jsonl_path.stem)}</title>
<style>
  body {{ font-family: system-ui, -apple-system, sans-serif; background: #0f172a; color: #e2e8f0; margin: 24px; }}
  h1 {{ margin-bottom: 4px; color: #38bdf8; }}
  .stats {{ display: flex; gap: 16px; margin: 16px 0 24px; flex-wrap: wrap; }}
  .card {{ background: #1e293b; border: 1px solid #334155; border-radius: 8px; padding: 12px 16px; min-width: 140px; }}
  .card b {{ display: block; font-size: 20px; color: #f8fafc; }}
  table {{ width: 100%; border-collapse: collapse; background: #1e293b; border-radius: 8px; overflow: hidden; }}
  th, td {{ text-align: left; padding: 10px 12px; border-bottom: 1px solid #334155; font-size: 13px; vertical-align: top; }}
  th {{ background: #0b1220; color: #94a3b8; text-transform: uppercase; font-size: 11px; letter-spacing: 0.05em; }}
  .pill {{ padding: 2px 8px; border-radius: 999px; font-weight: 600; font-size: 11px; }}
  .pill.ok {{ background: #064e3b; color: #34d399; }}
  .pill.err {{ background: #7f1d1d; color: #fca5a5; }}
  code {{ color: #cbd5e1; font-size: 12px; word-break: break-word; }}
</style>
</head>
<body>
  <h1>GhostHand Session Replay: {html.escape(jsonl_path.name)} <span class='pill {chain_cls}'>{chain_label}</span></h1>
  <div class="stats">
    <div class="card"><span>Total Events</span><b>{stats.total_events}</b></div>
    <div class="card"><span>Succeeded</span><b>{stats.success_count}</b></div>
    <div class="card"><span>Blocked / Failed</span><b>{stats.failure_count}</b></div>
    <div class="card"><span>Avg Latency</span><b>{stats.avg_elapsed_ms:.1f} ms</b></div>
    <div class="card"><span>Audit Chain</span><b>{html.escape(chain.reason)}</b></div>
  </div>
  <table>
    <thead>
      <tr><th>Seq</th><th>Status</th><th>Kind</th><th>Action</th><th>State</th><th>Latency</th><th>Receipt</th><th>Message</th><th>Details</th></tr>
    </thead>
    <tbody>
      {"".join(rows)}
    </tbody>
  </table>
</body>
</html>
"""
    out.write_text(doc, encoding="utf-8")
    return out
