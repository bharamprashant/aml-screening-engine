"""Hash-chained audit trail in the database (one chain per tenant, plus 'system').

Same idea as amlscreen/audit.py: each event stores the hash of the previous one, so an
edited or deleted row breaks the chain. Tamper-evident, not tamper-proof: anchoring the
head hash outside the database is an M2/production control.

Events carry IDs, states and reasons, not raw identifiers (masked values only).
"""

from __future__ import annotations

import hashlib

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import AuditEvent, dumps, utcnow

GENESIS = "0" * 64


def _hash(prev: str, ts: str, actor: str, event: str, data: dict) -> str:
    return hashlib.sha256((prev + dumps({"ts": ts, "actor": actor, "event": event, "data": data})).encode()).hexdigest()


def record(s: Session, tenant_id: str, actor: str, event: str, data: dict) -> AuditEvent:
    last = s.scalars(select(AuditEvent).where(AuditEvent.tenant_id == tenant_id)
                     .order_by(AuditEvent.id.desc()).limit(1)).first()
    prev = last.hash if last else GENESIS
    ts = utcnow().isoformat()
    ev = AuditEvent(tenant_id=tenant_id, ts=ts, actor=actor, event=event, data=data,
                    prev=prev, hash=_hash(prev, ts, actor, event, data))
    s.add(ev)
    s.flush()
    return ev


def verify(s: Session, tenant_id: str) -> tuple[bool, str]:
    prev = GENESIS
    rows = s.scalars(select(AuditEvent).where(AuditEvent.tenant_id == tenant_id).order_by(AuditEvent.id)).all()
    for n, r in enumerate(rows, start=1):
        if r.prev != prev:
            return False, f"event {n} (id {r.id}): previous-hash link broken"
        if r.hash != _hash(prev, r.ts, r.actor, r.event, r.data):
            return False, f"event {n} (id {r.id}): content does not match its hash"
        prev = r.hash
    return True, f"{len(rows)} events, chain intact"
