"""Database side of Fraud Hunter: store assessed applications, record outcomes, manage shared markers.

Tenant isolation: every application query is scoped by tenant. Markers are shared only inside a closed
group the tenant belongs to; members see a hit and its reason, never who contributed it.
Retention: markers expire (default 36 months, MARKER_MONTHS env); a disputed marker stops counting at once.
"""

from __future__ import annotations

import os
from datetime import timezone, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit, fraud
from .db import FraudApplication, FraudGroupMember, FraudMarker, Tenant, scoped, utcnow
from .identifiers import tenant_key

MARKER_REASONS = ("CONFIRMED_FRAUD", "MULE_ACCOUNT", "SYNTHETIC_IDENTITY", "ACCOUNT_TAKEOVER")
MAX_BOOK = 200_000


def _aware(d):
    """SQLite returns naive datetimes; treat them as UTC."""
    return d if d is None or d.tzinfo else d.replace(tzinfo=timezone.utc)


def groups_of(s: Session, tenant_id: str) -> list[str]:
    return [m.group_id for m in s.scalars(select(FraudGroupMember).where(FraudGroupMember.tenant_id == tenant_id))]


def add_member(s: Session, group_id: str, tenant_id: str) -> None:
    if s.get(FraudGroupMember, (group_id, tenant_id)) is None:
        s.add(FraudGroupMember(group_id=group_id, tenant_id=tenant_id))
        s.flush()


def load_book(s: Session, tenant_id: str) -> fraud.Book:
    book = fraud.Book()
    for r in s.scalars(scoped(FraudApplication, tenant_id).order_by(FraudApplication.id.desc()).limit(MAX_BOOK)):
        book.add(fraud.App(r.ref, _aware(r.created_at), r.ids, r.status, r.country, r.company_age_days, r.entity_type))
    return book


def marker_hits(s: Session, tenant_id: str, norm_ids: dict) -> tuple[list[dict], dict]:
    """Return (hits, group_hashes). group_hashes lets us contribute later without re-reading raw values."""
    groups = groups_of(s, tenant_id)
    hits, by_group = [], {}
    now = utcnow()
    for g in groups:
        gk = fraud.group_key(g)
        hashed = fraud.hash_ids(gk, norm_ids)
        by_group[g] = hashed
        wanted = {(k, h): k for k, hs in hashed.items() if k in ("phone", "email", "iban", "device", "company", "director") for h in hs}
        if not wanted:
            continue
        for m in s.scalars(select(FraudMarker).where(FraudMarker.group_id == g,
                                                      FraudMarker.idx.in_([h for _, h in wanted]),
                                                      FraudMarker.status == "ACTIVE")):
            if (m.kind, m.idx) in wanted and _aware(m.expires_at) > now:
                hits.append({"kind": m.kind, "reason": m.reason, "marker_id": m.id})
    return hits, by_group


def assess_and_store(s: Session, tenant: Tenant, actor: str, inp: dict, sanctions_outcome: str | None = None) -> dict:
    ref = inp["customer_ref"]
    n = fraud.normalise(inp)
    key = tenant_key(tenant)
    ids = fraud.hash_ids(key, n["ids"])
    book = load_book(s, tenant.id)
    hits, by_group = marker_hits(s, tenant.id, {k: v for k, v in n["ids"].items() if k != "surname"})
    now = utcnow()
    app = fraud.App(ref, now, ids, "OPEN", (inp.get("country") or None), inp.get("company_age_days"),
                    inp.get("entity_type", "person"))
    result = fraud.assess(book, app, flags=n["flags"], marker_hits=hits, sanctions_outcome=sanctions_outcome, now=now)
    result["input_notes"] = n["notes"]
    result["markers"] = hits
    row = s.scalars(scoped(FraudApplication, tenant.id).where(FraudApplication.ref == ref)).first()
    if row is None:
        row = FraudApplication(tenant_id=tenant.id, ref=ref)
        s.add(row)
    row.entity_type, row.country, row.company_age_days = app.entity_type, app.country, app.company_age_days
    row.ids, row.score, row.band, row.created_at = ids, result["score"], result["band"], now
    row.group_ids = by_group
    s.flush()
    audit.record(s, tenant.id, actor, "fraud.assessed",
                 {"ref": ref, "score": result["score"], "band": result["band"],
                  "reasons": [r["code"] for r in result["reasons"]], "engine": fraud.ENGINE_VERSION})
    result["ref"] = ref
    return result


def record_outcome(s: Session, tenant: Tenant, actor: str, ref: str, status: str, contribute_group: str | None = None,
                   reason: str = "CONFIRMED_FRAUD") -> dict:
    row = s.scalars(scoped(FraudApplication, tenant.id).where(FraudApplication.ref == ref)).first()
    if row is None:
        raise KeyError(ref)
    row.status = status
    added = 0
    if status == "CONFIRMED_FRAUD" and contribute_group:
        if contribute_group not in groups_of(s, tenant.id):
            raise PermissionError("tenant is not a member of that fraud group")
        if reason not in MARKER_REASONS:
            raise ValueError("unknown marker reason")
        months = int(os.environ.get("NEXUS_MARKER_MONTHS", "36"))
        for kind, hs in (row.group_ids.get(contribute_group) or {}).items():
            if kind not in ("phone", "email", "iban", "device", "company", "director"):
                continue
            for h in hs:
                exists = s.scalars(select(FraudMarker).where(FraudMarker.group_id == contribute_group, FraudMarker.kind == kind,
                                                             FraudMarker.idx == h, FraudMarker.status == "ACTIVE")).first()
                if exists is None:
                    s.add(FraudMarker(group_id=contribute_group, kind=kind, idx=h, reason=reason, contributor=tenant.id,
                                      expires_at=utcnow() + timedelta(days=30 * months)))
                    added += 1
    s.flush()
    audit.record(s, tenant.id, actor, "fraud.outcome", {"ref": ref, "status": status, "markers_added": added,
                                                        "group": contribute_group})
    return {"ref": ref, "status": status, "markers_added": added}


def dispute_marker(s: Session, tenant: Tenant, actor: str, marker_id: int, note: str) -> dict:
    m = s.get(FraudMarker, marker_id)
    if m is None or m.group_id not in groups_of(s, tenant.id):
        raise KeyError(marker_id)
    m.status, m.dispute_note = "DISPUTED", note[:1000]
    s.flush()
    audit.record(s, tenant.id, actor, "fraud.marker_disputed", {"marker": marker_id})
    return {"marker": marker_id, "status": m.status}


def resolve_marker(s: Session, tenant: Tenant, actor: str, marker_id: int, uphold: bool) -> dict:
    m = s.get(FraudMarker, marker_id)
    if m is None or m.contributor != tenant.id:
        raise KeyError(marker_id)      # only the contributing member can resolve
    m.status = "ACTIVE" if uphold else "WITHDRAWN"
    s.flush()
    audit.record(s, tenant.id, actor, "fraud.marker_resolved", {"marker": marker_id, "status": m.status})
    return {"marker": marker_id, "status": m.status}
