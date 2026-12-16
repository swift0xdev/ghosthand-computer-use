"""Tamper-evident hash-chained JSONL session audit logger with optional HMAC-SHA256 receipts."""

from __future__ import annotations

import hashlib
import hmac
import json
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from ghosthand.policy.redactor import scrub_dict, scrub_secrets

GENESIS_HASH = "0" * 64


class SessionEvent(BaseModel):
    seq: int
    timestamp_ms: int
    kind: str
    action: str
    ok: bool = True
    state_id_before: str | None = None
    state_id_after: str | None = None
    elapsed_ms: float = 0.0
    message: str = ""
    details: dict[str, Any] = Field(default_factory=dict)
    prev_hash: str = ""
    event_hash: str = ""
    signature: str | None = None


def canonical_event_bytes(event: SessionEvent) -> bytes:
    """Deterministic canonical JSON representation used for SHA-256 hash chaining."""
    payload = {
        "seq": event.seq,
        "timestamp_ms": event.timestamp_ms,
        "kind": event.kind,
        "action": event.action,
        "ok": event.ok,
        "state_id_before": event.state_id_before,
        "state_id_after": event.state_id_after,
        "elapsed_ms": event.elapsed_ms,
        "message": event.message,
        "details": event.details,
        "prev_hash": event.prev_hash,
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def compute_event_hash(event: SessionEvent) -> str:
    return hashlib.sha256(canonical_event_bytes(event)).hexdigest()


def compute_event_signature(event_hash: str, signing_key: str) -> str:
    return hmac.new(
        signing_key.encode("utf-8"),
        event_hash.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()


class SessionRecorder:
    """Thread-safe hash-chained JSONL writer for tamper-evident desktop automation audit trails."""

    def __init__(
        self,
        directory: Path,
        *,
        enabled: bool = True,
        session_id: str | None = None,
        scrub_secrets_enabled: bool = True,
        signing_key: str | None = None,
    ) -> None:
        self.enabled = enabled
        self.scrub_secrets_enabled = scrub_secrets_enabled
        self._signing_key = signing_key
        self.session_id = session_id or f"gh_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
        self.directory = directory
        self.log_path = self.directory / f"{self.session_id}.jsonl"
        self._lock = threading.Lock()
        self._seq = 0
        self._last_hash = GENESIS_HASH

        if self.enabled:
            self.directory.mkdir(parents=True, exist_ok=True)

    @property
    def last_hash(self) -> str:
        with self._lock:
            return self._last_hash

    def record(
        self,
        *,
        kind: str,
        action: str,
        ok: bool = True,
        state_id_before: str | None = None,
        state_id_after: str | None = None,
        elapsed_ms: float = 0.0,
        message: str = "",
        details: dict[str, Any] | None = None,
    ) -> SessionEvent:
        with self._lock:
            self._seq += 1
            safe_msg = scrub_secrets(message) if self.scrub_secrets_enabled else message
            safe_details = scrub_dict(details or {}) if self.scrub_secrets_enabled else (details or {})
            base = SessionEvent(
                seq=self._seq,
                timestamp_ms=int(time.time() * 1000),
                kind=kind,
                action=action,
                ok=ok,
                state_id_before=state_id_before,
                state_id_after=state_id_after,
                elapsed_ms=round(elapsed_ms, 2),
                message=safe_msg,
                details=safe_details,
                prev_hash=self._last_hash,
            )
            ev_hash = compute_event_hash(base)
            sig = compute_event_signature(ev_hash, self._signing_key) if self._signing_key else None
            ev = base.model_copy(update={"event_hash": ev_hash, "signature": sig})
            self._last_hash = ev_hash
            if self.enabled:
                with self.log_path.open("a", encoding="utf-8") as fh:
                    fh.write(ev.model_dump_json() + "\n")
            return ev

    def tail(self, limit: int = 50) -> list[SessionEvent]:
        if not self.log_path.exists():
            return []
        lines = self.log_path.read_text(encoding="utf-8").splitlines()
        out: list[SessionEvent] = []
        for raw in lines[-limit:]:
            raw = raw.strip()
            if not raw:
                continue
            out.append(SessionEvent.model_validate_json(raw))
        return out
