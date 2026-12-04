"""Ongoing monitoring: react to list changes and replay past screenings.

* Additions and amendments: rescreen monitored customers against the changed entities only.
* Delistings: never close anything automatically. Customers with a case or suppression on
  that entity get a LIST_CHANGE review task showing the designation status per authority,
  so "EU delisted, UN still active" is visible to the reviewer.
* Replay: rerun a past screening with the exact snapshots and policy it used, and show
  whether the result is identical.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from . import audit
from .db import Case, Customer, Screening, Suppression, Tenant, scoped
from .policy import TenantPolicy
from .screening import open_case_for, run
from .sources import latest_published, records_of


def on_list_change(s: Session, change: dict, authority: str, actor: str = "monitor") -> dict:
    if change.get("status") != "PUBLISHED" or change.get("duplicate"):
        return {"rescreened": 0, "cases": [], "list_change_tasks": []}
    touched = set(change["added"]) | set(change["changed"])
    delisted = set(change["delisted"])
    summary = {"rescreened": 0, "cases": [], "list_change_tasks": []}
    for tenant in s.query(Tenant).all():
        policy = TenantPolicy(**tenant.policy)
        if authority not in policy.authorities():
            continue
        customers = s.scalars(scoped(Customer, tenant.id).where(Customer.monitored.is_(True))).all()
        for cust in customers:
            if touched:
                scr = run(s, tenant, cust, trigger="list_change", actor=actor, only_entities=touched)
                summary["rescreened"] += 1
                if scr.outcome == "ALERT":
                    summary["cases"].append(scr.id)
            if delisted:
                summary["list_change_tasks"] += _delisting_tasks(s, tenant, cust, delisted, authority, actor, policy)
    return summary


def _delisting_tasks(s, tenant, cust, delisted, authority, actor, policy) -> list[str]:
    related = set()
    for c in s.scalars(scoped(Case, tenant.id)).all():
        scr = s.get(Screening, c.screening_id)
        if scr and scr.customer_id == cust.id:
            related |= {i["entity_ref"] for i in c.items} & delisted
    for sup in s.scalars(scoped(Suppression, tenant.id).where(Suppression.customer_id == cust.id,
                                                             Suppression.invalidated_at.is_(None))).all():
        if sup.entity_ref in delisted:
            related.add(sup.entity_ref)
    tasks = []
    for ent in sorted(related):
        scr = run(s, tenant, cust, trigger="list_change", actor=actor, only_entities={ent}, open_case=False)
        cands = [c for c in _candidates(scr) if c.entity_ref == ent]
        status = []
        for a in policy.authorities():
            row = latest_published(s, a)
            for r in (records_of(row) if row else []):
                if r.entity_ref == ent:
                    status.append(f"{a}: {r.status.value}")
        note = (f"{authority} changed the designation of {ent}. Current status per authority: "
                + (", ".join(status) or "none") + ". Review whether earlier decisions and any restrictions still apply; "
                "nothing has been released or closed automatically.")
        if cands:
            case = open_case_for(s, tenant, scr, cands, actor, policy, kind="LIST_CHANGE", note=note)
            tasks.append(case.id)
    return tasks


def _candidates(scr: Screening):
    from .domain import Candidate
    return [Candidate(**c) for c in scr.result["candidates"]]


def replay(s: Session, tenant: Tenant, screening_id: str, actor: str) -> dict:
    orig = s.scalars(scoped(Screening, tenant.id).where(Screening.id == screening_id)).first()
    if orig is None:
        raise LookupError("screening not found")
    cust = s.get(Customer, orig.customer_id)
    again = run(s, tenant, cust, trigger="replay", actor=actor, policy=TenantPolicy(**orig.policy),
                snapshot_ids=orig.snapshot_ids, persist=False)
    strip = lambda r: [(c["entity_ref"], c["state"], c["name_similarity"], c["alertable"]) for c in r["candidates"]]
    identical = strip(orig.result) == strip(again.result) and orig.outcome == again.outcome
    audit.record(s, tenant.id, actor, "replayed", {"screening_id": screening_id, "identical": identical,
                                                   "snapshot_ids": orig.snapshot_ids, "policy_version": orig.policy_version})
    return {"screening_id": screening_id, "identical": identical, "original_outcome": orig.outcome,
            "replay_outcome": again.outcome, "policy_version": orig.policy_version, "snapshot_ids": orig.snapshot_ids,
            "note": ("Replay uses the original snapshots and policy. Customer data is today's; "
                     "if the customer record changed since, differences are expected.")}
