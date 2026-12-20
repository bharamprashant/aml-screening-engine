"""Public access: a stateless "Try it" screening and a nightly-reset playground.

Safety rules for anything the public can reach (docs/PUBLIC_USE.md):
* "Try it" (/try, POST /v1/sandbox/screenings) stores NOTHING about the input: no customer row,
  no screening row, no audit entry with the name. Only a counter is kept. Identifiers are not
  accepted at all, so nobody is invited to type a personal identity number.
* The playground is a separate tenant with published keys for analyst, reviewer and auditor roles
  only (no admin, no MLRO). Its data is wiped and re-seeded with fictional customers every night.
* Reference data (lists) can only be changed with a private admin key.
* Both are rate-limited per client (see security.py).
"""

from __future__ import annotations

import os
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from . import screening
from .assist import with_assist
from .db import (AuditEvent, Case, FilingReport, Customer, Screening, Suppression, Tenant, FraudApplication,
                 TmCase, TmIngestion, TmRule, TmRun, TmTransaction)
from .domain import ScreeningRequestIn
from .fixtures import create_key, create_tenant
from .policy import SourceRequirement, TenantPolicy

SANDBOX = "sandbox"
PLAYGROUND = "playground"
PLAYGROUND_KEYS = {"analyst": "playground-analyst", "reviewer": "playground-reviewer", "auditor": "playground-auditor"}
PLAYGROUND_USERS = {"analyst": "visitor-analyst", "reviewer": "visitor-reviewer", "auditor": "visitor-auditor"}


def enabled() -> bool:
    return os.environ.get("NEXUS_PUBLIC", "0") == "1"


def real_sources() -> list[str]:
    return [a.strip().upper() for a in os.environ.get("NEXUS_PUBLIC_SOURCES", "UN,EU,OFAC").split(",") if a.strip()]


# TEMPORARY demo setting (17 Dec 2026): the EU list server was down, so the public demo accepts a list up to
# 250 hours old instead of the 48-hour default. The age is still shown on every result. Set
# NEXUS_PUBLIC_MAX_AGE_HOURS=48 (or change this default back) to restore the stricter policy.
PUBLIC_MAX_AGE_HOURS = int(os.environ.get("NEXUS_PUBLIC_MAX_AGE_HOURS", "250"))


def _req(a: str) -> SourceRequirement:
    return SourceRequirement(authority=a, max_age_hours=PUBLIC_MAX_AGE_HOURS if a in real_sources() else 48)


def ensure_public_tenants(s: Session) -> None:
    create_tenant(s, TenantPolicy(
        tenant_id=SANDBOX, description="Public 'Try it': official lists only, nothing stored",
        required_sources=[_req(a) for a in real_sources()],
        categories=["sanctions"], retrieval_threshold=80), "Public sandbox")
    create_tenant(s, TenantPolicy(
        tenant_id=PLAYGROUND, description="Public playground (fictional customers, reset nightly)",
        required_sources=[_req(a) for a in ["SYN-UN", "SYN-EU", "MOCK-PEP", *real_sources()]],
        retrieval_threshold=80), "Public playground (fictional)")
    for role, raw in PLAYGROUND_KEYS.items():
        create_key(s, PLAYGROUND, PLAYGROUND_USERS[role], role, raw)


def sandbox_screen(s: Session, req: ScreeningRequestIn) -> dict:
    """Screen without persisting anything about the subject."""
    t = s.get(Tenant, SANDBOX)
    cust = Customer(tenant_id=SANDBOX, customer_ref="sandbox", entity_type=req.entity_type, name=req.name,
                    dob=req.dob, nationality=req.nationality, identifiers=[], monitored=False, fingerprint="",
                    dob_verified=False)
    scr = screening.run(s, t, cust, trigger="sandbox", actor="public", persist=False)
    return {"job_health": scr.job_health, "outcome": scr.outcome, "policy_version": scr.policy_version,
            "engine_version": scr.engine_version, **with_assist(scr.result, req.name),
            "stored": False,
            "disclaimer": "Prototype. Not a compliance decision. Nothing you entered was stored."}


PLAYGROUND_SEED = [
    {"customer_ref": "P-1", "name": "Samir Example", "dob": "1979-05-12", "nationality": "SY",
     "identifiers": [{"type": "passport", "issuer": "SY", "value": "N0012345", "verified": True}]},
    {"customer_ref": "P-2", "name": "Samir Example", "dob": "1994-02-03", "dob_verified": True, "nationality": "SE"},
    {"customer_ref": "P-3", "name": "Sameer Exampel"},
    {"customer_ref": "P-4", "name": "Erik Exempelsson", "dob": "1968-02-02", "nationality": "SE"},
    {"customer_ref": "P-5", "name": "Anna Andersson", "dob": "1990-01-01", "nationality": "SE"},
]


def seed_playground_transactions(s: Session, tenant: Tenant) -> int:
    """A small fictional book (one customer per pattern, the innocent look-alikes, a few ordinary ones) so the monitoring API has something to evaluate."""
    from . import tm_store, tm_synth
    data = tm_synth.generate(7, 300)
    chosen, seen = [], set()
    for ref, lab in data["labels"].items():
        k = lab["typology"] or lab["lookalike"]
        if k and k not in seen:
            seen.add(k)
            chosen.append(ref)
    chosen += [r for r, l in data["labels"].items() if not l["typology"] and not l["lookalike"]][:3]
    n = 0
    for ref in chosen:
        rep = tm_store.ingest(s, tenant, "seed", sorted(data["customers"][ref], key=lambda e: e["booked_at"]), kind="batch")
        n += rep["reconciliation"]["accepted"]
    return n


def reset_playground(s: Session) -> dict:
    """Wipe every playground row (customers, screenings, cases, suppressions, audit) and re-seed."""
    ensure_public_tenants(s)
    for model in (Suppression, FilingReport, Case, Screening, Customer, AuditEvent, FraudApplication,
                  TmTransaction, TmIngestion, TmRule, TmRun, TmCase):
        s.execute(delete(model).where(model.tenant_id == PLAYGROUND))
    s.flush()
    t = s.get(Tenant, PLAYGROUND)
    for row in PLAYGROUND_SEED:
        cust = screening.upsert_customer(s, t, ScreeningRequestIn(**row))
        screening.run(s, t, cust, trigger="playground_seed", actor="seed")
    n_tx = seed_playground_transactions(s, t)
    return {"reset": True, "customers": len(PLAYGROUND_SEED), "transactions": n_tx}


def list_changes(s: Session, authorities: list[str], limit: int = 8) -> list[dict]:
    """Recent list activity per authority, from the system audit trail: what each daily check found.
    Public reference data only; counts plus a few entity references, never customer data."""
    from .db import AuditEvent, SourceHealthRow, utcnow
    out = []
    for a in authorities:
        rows = s.scalars(select(AuditEvent).where(
            AuditEvent.tenant_id == "system",
            AuditEvent.event.in_(["snapshot_published", "snapshot_unchanged", "snapshot_quarantined"]))
            .order_by(AuditEvent.id.desc()).limit(400)).all()
        events = []
        for r in rows:
            d = r.data or {}
            if d.get("authority") != a:
                continue
            kind = r.event.replace("snapshot_", "")
            events.append({"ts": r.ts, "kind": kind, "version": d.get("version", ""),
                           "added": len(d.get("added", [])), "changed": len(d.get("changed", [])),
                           "delisted": len(d.get("delisted", [])), "records": d.get("records"),
                           "sample": (d.get("added", []) + d.get("changed", []) + d.get("delisted", []))[:5]})
            if len(events) >= limit:
                break
        h = s.get(SourceHealthRow, a)
        age = None
        if h is not None and h.last_success_at is not None:
            ts = h.last_success_at if h.last_success_at.tzinfo else h.last_success_at.replace(tzinfo=utcnow().tzinfo)
            age = round((utcnow() - ts).total_seconds() / 3600, 1)
        out.append({"authority": a, "hours_since_last_successful_check": age, "events": events})
    return out


def evidence_table() -> dict:
    """The committed eval results (eval/RESULTS.md), shown as-is with its caveat. Not recomputed per request."""
    path = Path(__file__).resolve().parent.parent / "eval" / "RESULTS.md"
    if not path.exists():
        return {"rows": [], "header": [], "caveat": ""}
    lines = path.read_text(encoding="utf-8").splitlines()
    table = [ln for ln in lines if ln.startswith("|")]
    rows = [[c.strip() for c in ln.strip("|").split("|")] for ln in table if not set(ln) <= set("|- ")]
    caveat = next((ln for ln in lines if ln.startswith("**Read with care")), "")
    intro = next((ln for ln in lines if ln.startswith("Generated by")), "")
    return {"header": rows[0] if rows else [], "rows": rows[1:], "caveat": caveat.replace("**", ""), "intro": intro}
