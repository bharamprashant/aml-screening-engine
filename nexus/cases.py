"""Case review: named reviewers, written reasons, maker-checker on strong matches.

Rules (docs/GOVERNANCE.md):
* Only analyst, reviewer and MLRO roles decide; auditors and admins read.
* Every decision needs a reason of at least 15 characters.
* The same person never decides the same item twice (no self-approval).
* Dual-control items need a second, different person with reviewer or MLRO role.
  Agreement closes the item; disagreement escalates it.
* A final FALSE_POSITIVE creates a scoped, expiring, evidence-bound suppression.
* Nothing here releases funds or files reports: that stays with the bank's process.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from . import audit
from .db import Case, Customer, Screening, Suppression, Tenant, scoped, utcnow
from .domain import Decision
from .policy import TenantPolicy
from .screening import designation_fp, suppression_expiry, _index_for
from .db import SnapshotRow

DECIDING_ROLES = {"analyst", "reviewer", "mlro"}
CHECKER_ROLES = {"reviewer", "mlro"}
ACTIONS = {"CONFIRMED_MATCH", "FALSE_POSITIVE", "ESCALATE"}
MIN_REASON = 15


class CaseError(Exception):
    pass


def get_case(s: Session, tenant_id: str, case_id: str) -> Case:
    c = s.scalars(scoped(Case, tenant_id).where(Case.id == case_id)).first()
    if c is None:
        raise CaseError("case not found")   # same message for "other tenant": no enumeration
    return c


def decide(s: Session, tenant: Tenant, case_id: str, entity_ref: str, user: str, role: str,
           action: str, reason: str) -> Case:
    action = action.upper()
    case = get_case(s, tenant.id, case_id)
    if role not in DECIDING_ROLES:
        raise CaseError(f"role '{role}' may not decide cases")
    if action not in ACTIONS:
        raise CaseError(f"action must be one of {sorted(ACTIONS)}")
    if len(reason.strip()) < MIN_REASON:
        raise CaseError(f"reason must be at least {MIN_REASON} characters: name the evidence you relied on")
    items = [dict(i) for i in case.items]
    item = next((i for i in items if i["entity_ref"] == entity_ref), None)
    if item is None:
        raise CaseError("no such candidate in this case")
    if item["final"]:
        raise CaseError(f"this candidate is already closed as {item['final']}")
    if any(d["user"] == user for d in item["decisions"]):
        raise CaseError("you have already decided this item; a second, different reviewer must check it")
    first = not item["decisions"]
    if item["dual_control"] and not first and role not in CHECKER_ROLES:
        raise CaseError("the second decision on a strong match needs the reviewer or MLRO role")

    item["decisions"] = item["decisions"] + [{"user": user, "role": role, "action": action, "reason": reason,
                                              "ts": utcnow().isoformat()}]
    if action == "ESCALATE":
        item["final"] = "ESCALATED"
    elif item["dual_control"] and first:
        item["pending"] = action
    elif item["dual_control"]:
        item["final"] = action if item.get("pending") == action else "ESCALATED"
    else:
        item["final"] = action
    case.items = items

    finals = [i["final"] for i in items]
    if any(f == "ESCALATED" for f in finals):
        case.status = "ESCALATED"
    elif all(finals):
        case.status = "CLOSED"
    elif any(i.get("pending") and not i["final"] for i in items):
        case.status = "PENDING_SECOND_REVIEW"
    else:
        case.status = "OPEN"

    if item["final"] == Decision.FALSE_POSITIVE.value:
        _suppress(s, tenant, case, entity_ref, user, reason)
    audit.record(s, tenant.id, user, "case_decision", {"case_id": case.id, "entity_ref": entity_ref, "role": role,
                                                       "action": action, "reason": reason, "item_final": item["final"],
                                                       "case_status": case.status})
    return case


def _suppress(s: Session, tenant: Tenant, case: Case, entity_ref: str, user: str, reason: str) -> None:
    scr = s.get(Screening, case.screening_id)
    cust = s.get(Customer, scr.customer_id)
    rows = [s.get(SnapshotRow, i) for i in scr.snapshot_ids.values()]
    idx = _index_for([r for r in rows if r is not None])
    policy = TenantPolicy(**scr.policy)
    tagged = [(a, r) for a, r in idx.entities.get(entity_ref, []) if r.category in policy.categories]
    sup = Suppression(tenant_id=tenant.id, customer_id=cust.id, entity_ref=entity_ref, customer_fp=cust.fingerprint,
                      designation_fp=designation_fp(tagged), policy_version=scr.policy_version, case_id=case.id,
                      created_by=user, expires_at=suppression_expiry(policy), reason=reason)
    s.add(sup)
    s.flush()
    audit.record(s, tenant.id, user, "suppression_created", {"suppression_id": sup.id, "case_id": case.id,
                                                             "entity_ref": entity_ref, "expires": sup.expires_at.isoformat()})
