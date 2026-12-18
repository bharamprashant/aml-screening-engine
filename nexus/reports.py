"""Mock regulatory filing: draft a suspicious-activity report from a case, check it, approve it, "submit" it.

SIMULATION ONLY. Nothing in this module contacts any authority. "Submit" records a clearly labelled mock receipt so
the whole workflow (draft from evidence, pre-submission checks, named approval by a second person, submission record,
status, evidence pack, refile) can be shown and tested. A real connection to a financial intelligence unit needs the
authority's onboarding, certificates and format, which this project does not have and does not pretend to have.

Rules:
* A report can only be drafted from a case with a confirmed or escalated candidate.
* The draft narrative states only what the case record shows; the analyst edits it.
* Approval needs the checks to pass and a reviewer or MLRO who is not the drafter.
* Approved reports are frozen. A change is a new version (refile) that points back to the earlier one.
* Every step is written to the hash-chained audit trail.
"""

from __future__ import annotations

import hashlib
import os
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import audit
from .db import AuditEvent, Case, Customer, FilingReport, Screening, Tenant, dumps, scoped, utcnow
from .domain import Candidate

DRAFT_ROLES = {"analyst", "reviewer", "mlro"}
APPROVER_ROLES = {"reviewer", "mlro"}
FILING_DUE_DAYS = int(os.environ.get("NEXUS_FILING_DUE_DAYS", "3"))   # the firm's internal target; the legal clock is set by national law
MIN_NARRATIVE = 150
SIM = "SIMULATION: nothing was sent to any authority."

DESTINATIONS = {
    "FIU-SE-FILE-MOCK": {"label": "Swedish financial intelligence unit (simulated)", "intake": "FILE_UPLOAD",
                         "note": "In real life a file is prepared and uploaded by a person; this mock produces no file."},
    "FIU-DIRECT-API-MOCK": {"label": "An authority with direct API filing (simulated)", "intake": "DIRECT_API",
                            "note": "In real life this needs the authority's onboarding and credentials."},
}
FILING_STATES = ("DRAFT", "APPROVED", "SUBMITTED_MOCK")


def _aware(dt: datetime) -> datetime:
    """SQLite returns naive datetimes, Postgres aware ones; both mean UTC here."""
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


class ReportError(Exception):
    pass


def _get(s: Session, tenant_id: str, rid: str) -> FilingReport:
    r = s.scalars(scoped(FilingReport, tenant_id).where(FilingReport.id == rid)).first()
    if r is None:
        raise ReportError("report not found")
    return r


def get_report(s: Session, tenant_id: str, rid: str) -> FilingReport:
    return _get(s, tenant_id, rid)


def _next_id(s: Session, tenant_id: str) -> str:
    n = s.scalar(select(func.count()).select_from(FilingReport).where(FilingReport.tenant_id == tenant_id)) or 0
    return f"{tenant_id[:3].upper()}-R{n + 1:04d}"


def _case_facts(s: Session, tenant: Tenant, case: Case) -> dict:
    scr = s.get(Screening, case.screening_id)
    cust = s.get(Customer, scr.customer_id)
    cands = {c["entity_ref"]: Candidate(**c) for c in scr.result["candidates"]}
    matched, last_ts = [], None
    for i in case.items:
        if i.get("final") not in ("CONFIRMED_MATCH", "ESCALATED"):
            continue
        c = cands.get(i["entity_ref"])
        if c is None:
            continue
        for d in i["decisions"]:
            last_ts = max(last_ts or d["ts"], d["ts"])
        matched.append({"entity_ref": c.entity_ref, "matched_name": c.matched_name, "state": c.state.value,
                        "final": i["final"], "name_similarity": c.name_similarity,
                        "evidence": [{"field": e.attribute, "agreement": e.agreement.value, "detail": e.detail} for e in c.evidence],
                        "listings": [{"authority": d.authority, "source_ref": d.source_ref, "programme": d.programme,
                                      "snapshot_version": d.snapshot_version} for d in c.designations],
                        "decisions": [{"user": d["user"], "role": d["role"], "action": d["action"], "reason": d["reason"],
                                       "ts": d["ts"]} for d in i["decisions"]]})
    return {"customer": cust, "screening": scr, "matched": matched, "last_decision_ts": last_ts}


def _narrative(cust: Customer, scr: Screening, matched: list[dict]) -> str:
    vers = ", ".join(f"{x['authority']} {x['snapshot_version']}" for x in scr.result.get("sources", []) if x.get("snapshot_version"))
    lines = [f"Customer {cust.customer_ref} ({cust.name}) was screened on {scr.created_at.date().isoformat()} against the "
             f"sanctions lists held at that time ({vers or 'versions are in the screening record'})."]
    for m in matched:
        agree = [e["field"] for e in m["evidence"] if e["agreement"] == "AGREE"]
        contra = [e["field"] for e in m["evidence"] if e["agreement"] == "CONTRADICT"]
        ev = []
        if agree:
            ev.append("agreeing on " + ", ".join(agree))
        if contra:
            ev.append("contradicting on " + ", ".join(contra))
        listed = "; ".join(f"{d['authority']} {d['source_ref']}" for d in m["listings"]) or "listing details are in the case"
        outcome = ("The match was confirmed by the reviewers." if m["final"] == "CONFIRMED_MATCH"
                   else "The case was escalated for assessment by the MLRO.")
        lines.append(f"The name matched listed entry {m['matched_name']} ({listed}) with name similarity "
                     f"{m['name_similarity']:.0f}" + (f", {'; '.join(ev)}" if ev else "") + f". {outcome}")
        for d in m["decisions"]:
            lines.append(f"{d['role'].upper()} {d['user']} recorded {d['action']} on {d['ts'][:10]}: {d['reason']}")
    lines.append("This draft was assembled from the case record only. The analyst must add anything the record does not show "
                 "(for example transactions and the grounds for suspicion) before approval.")
    return "\n".join(lines)


def draft(s: Session, tenant: Tenant, case_id: str, user: str, role: str, destination: str = "FIU-SE-FILE-MOCK") -> FilingReport:
    if role not in DRAFT_ROLES:
        raise ReportError(f"role '{role}' may not draft reports")
    if destination not in DESTINATIONS:
        raise ReportError(f"destination must be one of {sorted(DESTINATIONS)}")
    case = s.scalars(scoped(Case, tenant.id).where(Case.id == case_id)).first()
    if case is None:
        raise ReportError("case not found")
    facts = _case_facts(s, tenant, case)
    if not facts["matched"]:
        raise ReportError("this case has no confirmed or escalated candidate, so there is nothing to report yet")
    existing = s.scalars(scoped(FilingReport, tenant.id).where(FilingReport.case_id == case_id)).first()
    if existing is not None:
        raise ReportError(f"report {existing.id} already exists for this case; refile it to make a new version")
    cust, scr = facts["customer"], facts["screening"]
    base = facts["last_decision_ts"]
    start = _aware(datetime.fromisoformat(base)) if base else utcnow()
    fields = {"subject": {"customer_ref": cust.customer_ref, "name": cust.name, "dob": cust.dob, "nationality": cust.nationality,
                          "identifiers": [{k: v for k, v in i.items() if k != "bidx"} for i in cust.identifiers]},
              "matched_entries": facts["matched"], "screening_id": scr.id, "case_id": case.id,
              "grounds": "Sanctions-list match confirmed or escalated in case review."}
    r = FilingReport(id=_next_id(s, tenant.id), tenant_id=tenant.id, case_id=case.id, version=1,
                     report_type="SUSPICIOUS_ACTIVITY", status="DRAFT", destination=destination,
                     narrative=_narrative(cust, scr, facts["matched"]), fields=fields, drafted_by=user, approvals=[],
                     due_at=start + timedelta(days=FILING_DUE_DAYS), receipt=None, prior_report_id=None)
    s.add(r)
    s.flush()
    audit.record(s, tenant.id, user, "report_drafted", {"report_id": r.id, "case_id": case.id, "version": 1,
                                                        "destination": destination, "mock": True})
    return r


def edit(s: Session, tenant: Tenant, rid: str, user: str, role: str, narrative: str | None = None,
         destination: str | None = None, grounds: str | None = None) -> FilingReport:
    r = _get(s, tenant.id, rid)
    if role not in DRAFT_ROLES:
        raise ReportError(f"role '{role}' may not edit reports")
    if r.status != "DRAFT":
        raise ReportError("only a draft can be edited; refile an approved or submitted report to change it")
    if destination is not None:
        if destination not in DESTINATIONS:
            raise ReportError(f"destination must be one of {sorted(DESTINATIONS)}")
        r.destination = destination
    if narrative is not None:
        r.narrative = narrative
    if grounds is not None:
        r.fields = {**r.fields, "grounds": grounds}
    r.fields = {**r.fields, "edited_by": user}      # the analyst has been through the draft
    r.updated_at = utcnow()
    audit.record(s, tenant.id, user, "report_edited", {"report_id": r.id, "version": r.version,
                                                       "narrative_sha": hashlib.sha256(r.narrative.encode()).hexdigest()[:16]})
    return r


def checks(r: FilingReport) -> list[dict]:
    """Pre-submission checks. Each returns ok plus a plain message, so the analyst sees what to fix."""
    f = r.fields
    subj = f.get("subject", {})
    out = [
        {"check": "Subject named", "ok": bool(subj.get("name", "").strip()), "message": "The subject needs a name."},
        {"check": "Subject has a date of birth or an identifier", "ok": bool(subj.get("dob") or subj.get("identifiers")),
         "message": "Add a date of birth or an identifier so the authority can identify the subject."},
        {"check": "At least one listed entry referenced", "ok": bool(f.get("matched_entries")),
         "message": "A sanctions report must point to the listed entry."},
        {"check": f"Narrative has at least {MIN_NARRATIVE} characters", "ok": len(r.narrative.strip()) >= MIN_NARRATIVE,
         "message": "Explain what was found and why it is suspicious."},
        {"check": "Narrative has no unfilled placeholders", "ok": "[" not in r.narrative and "TODO" not in r.narrative.upper(),
         "message": "Remove [brackets] and TODO text."},
        {"check": "Grounds for suspicion stated", "ok": len(f.get("grounds", "").strip()) >= 15,
         "message": "State the grounds in at least 15 characters."},
        {"check": "Analyst has reviewed and saved the draft", "ok": bool(f.get("edited_by")),
         "message": "Read the draft, add what the record does not show, and save it."},
        {"check": "Destination chosen", "ok": r.destination in DESTINATIONS, "message": "Choose where the report is to go."},
    ]
    return out


def approve(s: Session, tenant: Tenant, rid: str, user: str, role: str) -> FilingReport:
    r = _get(s, tenant.id, rid)
    if r.status != "DRAFT":
        raise ReportError(f"report is {r.status}, not a draft")
    if role not in APPROVER_ROLES:
        raise ReportError("approval needs the reviewer or MLRO role")
    if user == r.drafted_by:
        raise ReportError("the person who drafted the report cannot approve it; a second person must")
    bad = [c for c in checks(r) if not c["ok"]]
    if bad:
        raise ReportError("checks failed: " + "; ".join(f"{c['check']} ({c['message']})" for c in bad))
    r.approvals = r.approvals + [{"user": user, "role": role, "ts": utcnow().isoformat(),
                                  "narrative_sha": hashlib.sha256(r.narrative.encode()).hexdigest()}]
    r.status = "APPROVED"
    r.updated_at = utcnow()
    audit.record(s, tenant.id, user, "report_approved", {"report_id": r.id, "version": r.version, "role": role})
    return r


def payload_hash(r: FilingReport) -> str:
    return hashlib.sha256(dumps({"v": r.version, "type": r.report_type, "dest": r.destination, "fields": r.fields,
                                 "narrative": r.narrative}).encode()).hexdigest()


def submit_mock(s: Session, tenant: Tenant, rid: str, user: str, role: str) -> FilingReport:
    r = _get(s, tenant.id, rid)
    if role not in APPROVER_ROLES:
        raise ReportError("submitting needs the reviewer or MLRO role")
    if r.status == "SUBMITTED_MOCK":
        raise ReportError("this version was already submitted (simulated); refile to make a new version")
    if r.status != "APPROVED":
        raise ReportError("only an approved report can be submitted")
    ph = payload_hash(r)
    now = utcnow()
    dest = DESTINATIONS[r.destination]
    r.receipt = {"mock": True, "sent": False, "notice": SIM, "receipt_id": f"MOCK-{r.id}-v{r.version}-{ph[:8].upper()}",
                 "submitted_at": now.isoformat(), "submitted_by": user, "destination": r.destination,
                 "destination_label": dest["label"], "intake": dest["intake"], "payload_sha256": ph}
    r.status = "SUBMITTED_MOCK"
    r.updated_at = now
    audit.record(s, tenant.id, user, "report_submitted_mock", {"report_id": r.id, "version": r.version,
                                                                "receipt_id": r.receipt["receipt_id"], "mock": True,
                                                                "payload_sha256": ph})
    return r


def timeline(r: FilingReport) -> list[dict]:
    """Simulated status tracking after 'submission': received at once, accepted 30 seconds later."""
    if not r.receipt:
        return []
    t0 = _aware(datetime.fromisoformat(r.receipt["submitted_at"]))
    steps = [{"status": "SUBMITTED (simulated)", "at": t0.isoformat()},
             {"status": "RECEIVED (simulated)", "at": (t0 + timedelta(seconds=2)).isoformat()},
             {"status": "ACCEPTED (simulated)", "at": (t0 + timedelta(seconds=30)).isoformat()}]
    now = utcnow()
    return [x for x in steps if _aware(datetime.fromisoformat(x["at"])) <= now] or steps[:1]


def refile(s: Session, tenant: Tenant, rid: str, user: str, role: str) -> FilingReport:
    prior = _get(s, tenant.id, rid)
    if role not in DRAFT_ROLES:
        raise ReportError(f"role '{role}' may not draft reports")
    if prior.status != "SUBMITTED_MOCK":
        raise ReportError("only a submitted report can be refiled; edit a draft instead")
    later = s.scalars(scoped(FilingReport, tenant.id).where(FilingReport.prior_report_id == prior.id)).first()
    if later is not None:
        raise ReportError(f"a newer version {later.id} already exists")
    r = FilingReport(id=_next_id(s, tenant.id), tenant_id=tenant.id, case_id=prior.case_id, version=prior.version + 1,
                     report_type="CONTINUING_ACTIVITY", status="DRAFT", destination=prior.destination,
                     narrative=prior.narrative + f"\n\nContinuing activity: this report follows {prior.id} "
                               f"(receipt {prior.receipt['receipt_id']}). New information: ",
                     fields=prior.fields, drafted_by=user, approvals=[], due_at=utcnow() + timedelta(days=FILING_DUE_DAYS),
                     receipt=None, prior_report_id=prior.id)
    s.add(r)
    s.flush()
    audit.record(s, tenant.id, user, "report_refiled", {"report_id": r.id, "prior_report_id": prior.id, "version": r.version,
                                                        "mock": True})
    return r


def clock(r: FilingReport) -> dict:
    """Filing clock. Counts to the firm's internal target; stops when the (mock) submission is made."""
    end = datetime.fromisoformat(r.receipt["submitted_at"]) if r.receipt else utcnow()
    left = (_aware(r.due_at) - _aware(end)).total_seconds()
    if r.status == "SUBMITTED_MOCK":
        state, text = ("FILED_ON_TIME", "filed on time (simulated)") if left >= 0 else ("FILED_LATE", "filed late (simulated)")
    elif left < 0:
        late = int(-left // 86400)
        state, text = "OVERDUE", (f"overdue by {late} day(s)" if late else "overdue by under a day")
    else:
        d = int(left // 86400)
        state, text = "OPEN", (f"due in {d} day(s)" if d else "due within a day")
    return {"state": state, "text": text, "due_at": _aware(r.due_at).isoformat(), "target_days": FILING_DUE_DAYS}


def view(r: FilingReport) -> dict:
    return {"report_id": r.id, "case_id": r.case_id, "version": r.version, "report_type": r.report_type, "status": r.status,
            "mock": True, "notice": SIM, "destination": r.destination, "destination_info": DESTINATIONS.get(r.destination),
            "narrative": r.narrative, "fields": r.fields, "drafted_by": r.drafted_by, "approvals": r.approvals,
            "prior_report_id": r.prior_report_id, "created_at": r.created_at.isoformat(), "updated_at": r.updated_at.isoformat(),
            "clock": clock(r), "checks": checks(r), "receipt": r.receipt, "status_tracking": timeline(r)}


def pack(s: Session, tenant: Tenant, rid: str) -> dict:
    """Evidence pack for an auditor: the report, its checks, the case decisions and every audit event about it."""
    r = _get(s, tenant.id, rid)
    rows = s.scalars(scoped(AuditEvent, tenant.id).order_by(AuditEvent.id)).all()
    events = [{"id": e.id, "ts": e.ts, "actor": e.actor, "event": e.event, "data": e.data, "hash": e.hash}
              for e in rows if e.data.get("report_id") == r.id]
    ok, msg = audit.verify(s, tenant.id)
    return {"notice": SIM, "report": view(r), "audit_events": events, "audit_chain": {"intact": ok, "detail": msg},
            "exported_at": utcnow().isoformat()}


def list_reports(s: Session, tenant: Tenant, status: str | None = None, since: str | None = None, until: str | None = None):
    q = scoped(FilingReport, tenant.id).order_by(FilingReport.created_at.desc())
    if status:
        q = q.where(FilingReport.status == status.upper())
    rows = s.scalars(q).all()
    out = []
    for r in rows:
        d = r.created_at.date().isoformat()
        if (since and d < since) or (until and d > until):
            continue
        out.append(r)
    return out
