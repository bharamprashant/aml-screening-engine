"""Nexus Monitor persistence and governance around the pure engine in tm.py.

Rules of this module (benchmark, docs/research/transaction-monitoring-landscape.md):
* Ingestion is idempotent. The same event id with the same content is a DUPLICATE, with different content a CONFLICT;
  a change goes through a correction or a reversal, each stored as a new linked revision. Originals are never edited.
* A counterparty account is stored only as a tenant-keyed blind index plus a masked form.
* A rule version moves DRAFT -> SHADOW -> ACTIVE; activation needs a second person and a reason; rollback is explicit.
* Every evaluation stores the exact inputs and rule versions, so it can be replayed.
* Alerts raise a case for a person. Nothing is blocked, reported or cleared automatically.
* Fraud and sanctions results appear as labelled context and are never added to the transaction score.
"""
from __future__ import annotations

import hashlib
import math
import uuid
from datetime import datetime, timedelta, timezone

from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlalchemy import func, select

from . import audit, identifiers, tm, tm_synth
from .db import (Customer, FraudApplication, Screening, TmCase, TmIngestion, TmRule, TmRun, TmTransaction, dumps,
                 scoped, utcnow)

BASE_CURRENCY = "EUR"
MAX_BATCH = 500
OPEN_CASE = ("OPEN", "PENDING_SECOND_REVIEW", "ESCALATED")
DECIDING = {"analyst", "reviewer", "mlro"}
CHECKERS = {"reviewer", "mlro"}


class TmError(Exception):
    def __init__(self, msg: str, status: int = 409):
        super().__init__(msg)
        self.status = status


class TxnProp(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    type: str = Field(pattern="^(Boolean|Number|String|Date)$")
    value: object

    @field_validator("value")
    @classmethod
    def _typed(cls, v, info):
        t = info.data.get("type")
        ok = ((t == "Boolean" and isinstance(v, bool)) or
              (t == "Number" and isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)) or
              (t == "String" and isinstance(v, str) and len(v) <= 200) or
              (t == "Date" and isinstance(v, str) and _is_date(v)))
        if not ok:
            raise ValueError(f"value does not match declared type {t}")
        return v


def _is_date(v: str) -> bool:
    try:
        tm.parse_time(v)
        return True
    except ValueError:
        return False


class TxnIn(BaseModel):
    event_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9._:\-]+$")
    customer_ref: str = Field(min_length=1, max_length=64)
    direction: str = Field(pattern="^(IN|OUT)$")
    amount: float = Field(gt=0, le=1e12, allow_inf_nan=False)
    currency: str = Field(pattern="^[A-Z]{3}$")
    booked_at: str
    counterparty: str | None = Field(default=None, max_length=64)
    counterparty_country: str | None = Field(default=None, pattern="^[A-Z]{2}$")
    channel: str | None = Field(default=None, max_length=20)
    tx_type: str | None = Field(default=None, max_length=30)
    properties: list[TxnProp] = Field(default_factory=list, max_length=20)


def _normalise(t: TxnIn, tenant) -> dict:
    when = tm.parse_time(t.booked_at)
    if when > datetime.now(timezone.utc) + timedelta(days=1):
        raise ValueError("booked_at is in the future")
    idx = masked = None
    if t.counterparty:
        idx = identifiers.blind_index(identifiers.tenant_key(tenant), "counterparty", "TM", t.counterparty)
        masked = identifiers.mask(t.counterparty)
    d = {"event_id": t.event_id, "customer_ref": t.customer_ref, "direction": t.direction, "amount": round(t.amount, 2),
         "currency": t.currency, "booked_at": tm.iso(when), "counterparty_idx": idx, "counterparty_masked": masked,
         "counterparty_country": t.counterparty_country, "channel": t.channel, "tx_type": t.tx_type,
         "props": [p.model_dump() for p in t.properties]}
    d["content_hash"] = hashlib.sha256(dumps({k: v for k, v in d.items() if k != "counterparty_masked"}).encode()).hexdigest()
    return d


def _errmsg(e: ValidationError) -> str:
    return "; ".join(f"{'.'.join(str(x) for x in er['loc'])}: {er['msg']}" for er in e.errors()[:3])


def _latest(s, tenant_id: str, event_id: str) -> TmTransaction | None:
    return s.scalars(scoped(TmTransaction, tenant_id).where(TmTransaction.event_id == event_id)
                     .order_by(TmTransaction.revision.desc()).limit(1)).first()


# ------------------------------------------------------------------ ingestion

def ingest(s, tenant, actor: str, events: list[dict], kind: str = "batch") -> dict:
    if not events:
        raise TmError("send at least one event", 422)
    if len(events) > MAX_BATCH:
        raise TmError(f"at most {MAX_BATCH} events per request", 422)
    ing_id = str(uuid.uuid4())
    items, counts, rejections = [], {"received": len(events), "accepted": 0, "duplicate": 0, "conflict": 0, "rejected": 0}, []
    parsed: list[tuple[int, dict | None, str, object]] = []
    for n, raw in enumerate(events):
        try:
            parsed.append((n, _normalise(TxnIn(**raw), tenant), "", raw))
        except ValidationError as e:
            parsed.append((n, None, _errmsg(e), raw))
        except (ValueError, TypeError) as e:
            parsed.append((n, None, str(e), raw))
    # two queries for the whole batch instead of two per event (matters on a remote database)
    ids = list({d["event_id"] for _, d, _, _ in parsed if d})
    refs = list({d["customer_ref"] for _, d, _, _ in parsed if d})
    existing: dict[str, TmTransaction] = {}
    for i in range(0, len(ids), 400):
        for r in s.scalars(scoped(TmTransaction, tenant.id).where(TmTransaction.event_id.in_(ids[i:i + 400])).order_by(TmTransaction.revision)).all():
            existing[r.event_id] = r
    newest: dict[str, str] = {}
    for i in range(0, len(refs), 400):
        for ref, mx in s.execute(select(TmTransaction.customer_ref, func.max(TmTransaction.booked_at))
                                 .where(TmTransaction.tenant_id == tenant.id, TmTransaction.customer_ref.in_(refs[i:i + 400]))
                                 .group_by(TmTransaction.customer_ref)).all():
            newest[ref] = mx or ""
    for n, d, msg, raw in parsed:
        eid = (raw.get("event_id") if isinstance(raw, dict) else None) if d is None else d["event_id"]
        if d is None:
            counts["rejected"] += 1
            rejections.append({"index": n, "event_id": eid, "reason": msg})
            items.append({"index": n, "event_id": eid, "status": "REJECTED", "reason": msg})
            continue
        prev = existing.get(d["event_id"])
        if prev is not None:
            same = prev.content_hash == d["content_hash"] and prev.customer_ref == d["customer_ref"]
            counts["duplicate" if same else "conflict"] += 1
            r = "already received with identical content" if same else "event id already used with different content; send a correction or reversal"
            items.append({"index": n, "event_id": d["event_id"], "status": "DUPLICATE" if same else "CONFLICT", "revision": prev.revision, "reason": r})
            if not same:
                rejections.append({"index": n, "event_id": d["event_id"], "reason": r})
            continue
        ref = d["customer_ref"]
        late = d["booked_at"] < newest.get(ref, "")
        newest[ref] = max(newest.get(ref, ""), d["booked_at"])
        row = TmTransaction(tenant_id=tenant.id, revision=1, status="ACCEPTED", late=late, ingestion_id=ing_id, **d)
        s.add(row)
        existing[d["event_id"]] = row
        counts["accepted"] += 1
        items.append({"index": n, "event_id": d["event_id"], "status": "ACCEPTED", "revision": 1, "late": late})
    ing = TmIngestion(id=ing_id, tenant_id=tenant.id, actor=actor, kind=kind, counts=counts, rejections=rejections[:50])
    s.add(ing)
    audit.record(s, tenant.id, actor, "tm_ingest", {"ingestion_id": ing_id, "kind": kind, **counts})
    s.flush()
    return {"ingestion_id": ing_id, "reconciliation": counts, "items": items,
            "balanced": counts["received"] == counts["accepted"] + counts["duplicate"] + counts["conflict"] + counts["rejected"]}


def revise(s, tenant, actor: str, event_id: str, reason: str, body: dict | None) -> dict:
    """A correction (body given) or a reversal (no body). Stored as a new revision; the original stays."""
    if len(reason.strip()) < 5:
        raise TmError("reason must be at least 5 characters", 422)
    prev = _latest(s, tenant.id, event_id)
    if prev is None:
        raise TmError("event not found", 404)
    if prev.status == "REVERSED":
        raise TmError("this event is already reversed")
    if body is None:
        row = {c: getattr(prev, c) for c in ("event_id", "customer_ref", "direction", "amount", "currency", "booked_at", "counterparty_idx",
                                             "counterparty_masked", "counterparty_country", "channel", "tx_type", "props", "content_hash")}
        status = "REVERSED"
    else:
        try:
            row = _normalise(TxnIn(**{**body, "event_id": event_id}), tenant)
        except ValidationError as e:
            raise TmError(_errmsg(e), 422)
        except ValueError as e:
            raise TmError(str(e), 422)
        if row["customer_ref"] != prev.customer_ref:
            raise TmError("a correction cannot move an event to another customer")
        if row["content_hash"] == prev.content_hash:
            return {"event_id": event_id, "status": "DUPLICATE", "revision": prev.revision}
        status = "CORRECTED"
    ing_id = str(uuid.uuid4())
    s.add(TmTransaction(tenant_id=tenant.id, revision=prev.revision + 1, status=status, late=False, ingestion_id=ing_id,
                        reason=reason, **row))
    kind = "reversal" if status == "REVERSED" else "correction"
    counts = {"received": 1, "accepted": 1, "duplicate": 0, "conflict": 0, "rejected": 0}
    s.add(TmIngestion(id=ing_id, tenant_id=tenant.id, actor=actor, kind=kind, counts=counts, rejections=[]))
    audit.record(s, tenant.id, actor, f"tm_{kind}", {"ingestion_id": ing_id, "event_id": event_id, "revision": prev.revision + 1, "reason": reason})
    s.flush()
    return {"event_id": event_id, "status": status, "revision": prev.revision + 1, "ingestion_id": ing_id}


def _rows(s, tenant_id: str, customer_ref: str | None = None) -> list[TmTransaction]:
    q = scoped(TmTransaction, tenant_id)
    if customer_ref is not None:
        q = q.where(TmTransaction.customer_ref == customer_ref)
    latest: dict[str, TmTransaction] = {}
    for r in s.scalars(q.order_by(TmTransaction.revision)).all():
        latest[r.event_id] = r
    return [r for r in latest.values() if r.status != "REVERSED"]


def _as_dict(r: TmTransaction) -> dict:
    return {"event_id": r.event_id, "customer_ref": r.customer_ref, "direction": r.direction, "amount": r.amount,
            "currency": r.currency, "booked_at": r.booked_at, "counterparty": r.counterparty_idx,
            "counterparty_country": r.counterparty_country, "channel": r.channel}


def customer_refs(s, tenant_id: str) -> list[str]:
    return sorted({r.customer_ref for r in s.scalars(scoped(TmTransaction, tenant_id)).all()})


def ingestion_report(s, tenant_id: str) -> dict:
    ings = s.scalars(scoped(TmIngestion, tenant_id).order_by(TmIngestion.created_at.desc()).limit(50)).all()
    allrows = s.scalars(scoped(TmTransaction, tenant_id)).all()
    cur = _rows(s, tenant_id)
    return {"ingestions": [{"ingestion_id": i.id, "created_at": i.created_at.isoformat(), "actor": i.actor, "kind": i.kind,
                            "counts": i.counts, "rejections": i.rejections} for i in ings],
            "stock": {"events": len({r.event_id for r in allrows}), "current_transactions": len(cur),
                      "revisions": len(allrows), "corrected": sum(1 for r in allrows if r.status == "CORRECTED"),
                      "reversed": sum(1 for r in allrows if r.status == "REVERSED"), "late": sum(1 for r in allrows if r.late),
                      "customers": len({r.customer_ref for r in cur})}}


# ------------------------------------------------------------------ rules

def ensure_default_rules(s, tenant_id: str) -> None:
    if s.scalars(scoped(TmRule, tenant_id).limit(1)).first():
        return
    for d in tm.STARTER_RULES:
        s.add(TmRule(tenant_id=tenant_id, rule_key=d["key"], version=1, mode="ACTIVE", definition=d, created_by="system",
                     approved_by="system (starter catalogue)", history=[{"ts": utcnow().isoformat(), "actor": "system", "from": None,
                                                                       "to": "ACTIVE", "reason": "starter catalogue, illustrative opening values"}]))
    s.flush()


def rule_view(r: TmRule) -> dict:
    return {"rule_key": r.rule_key, "version": r.version, "mode": r.mode, "title": r.definition.get("title"),
            "family": r.definition.get("family"), "type": r.definition.get("type"), "score": r.definition.get("score"),
            "created_by": r.created_by, "approved_by": r.approved_by, "definition": r.definition, "history": r.history}


def list_rules(s, tenant_id: str) -> list[dict]:
    ensure_default_rules(s, tenant_id)
    return [rule_view(r) for r in s.scalars(scoped(TmRule, tenant_id).order_by(TmRule.rule_key, TmRule.version)).all()]


def create_rule(s, tenant, actor: str, definition: dict) -> dict:
    ensure_default_rules(s, tenant.id)
    errs = tm.validate_rule(definition)
    if errs:
        raise TmError("; ".join(errs), 422)
    top = s.scalar(select(func.max(TmRule.version)).where(TmRule.tenant_id == tenant.id, TmRule.rule_key == definition["key"])) or 0
    r = TmRule(tenant_id=tenant.id, rule_key=definition["key"], version=top + 1, mode="DRAFT", definition=definition, created_by=actor,
               history=[{"ts": utcnow().isoformat(), "actor": actor, "from": None, "to": "DRAFT", "reason": "created"}])
    s.add(r)
    audit.record(s, tenant.id, actor, "tm_rule_created", {"rule_key": r.rule_key, "version": r.version})
    s.flush()
    return rule_view(r)


def _fired_customers(s, tenant_id: str, rule_def: dict) -> int:
    n = 0
    by: dict[str, list] = {}
    for r in _rows(s, tenant_id):
        by.setdefault(r.customer_ref, []).append(_as_dict(r))
    for tx in by.values():
        n += any(x["outcome"] == "FIRED" for x in tm.evaluate(tx, [{**rule_def, "_mode": "SHADOW"}])["rules"])
    return n


def transition(s, tenant, actor: str, role: str, key: str, version: int, to: str, reason: str) -> dict:
    ensure_default_rules(s, tenant.id)
    r = s.scalars(scoped(TmRule, tenant.id).where(TmRule.rule_key == key, TmRule.version == version)).first()
    if r is None:
        raise TmError("rule version not found", 404)
    to = to.upper()
    frm = r.mode
    if len(reason.strip()) < 15 and to in ("ACTIVE", "RETIRED"):
        raise TmError("a reason of at least 15 characters is required", 422)
    note = {}
    if (frm, to) == ("DRAFT", "SHADOW"):
        if role not in DECIDING | {"admin"}:
            raise TmError("your role cannot do this", 403)
    elif (frm, to) == ("SHADOW", "ACTIVE"):
        if role not in CHECKERS | {"admin"}:
            raise TmError("activation needs the reviewer, MLRO or admin role", 403)
        if actor == r.created_by:
            raise TmError("four-eyes: the person who wrote this rule version cannot activate it")
        note = {"fired_on_customers_at_activation": _fired_customers(s, tenant.id, r.definition)}
        for other in s.scalars(scoped(TmRule, tenant.id).where(TmRule.rule_key == key, TmRule.mode == "ACTIVE")).all():
            other.mode = "RETIRED"
            other.history = other.history + [{"ts": utcnow().isoformat(), "actor": actor, "from": "ACTIVE", "to": "RETIRED",
                                              "reason": f"replaced by version {version}"}]
        r.approved_by = actor
    elif (frm, to) == ("RETIRED", "ACTIVE"):
        if role not in {"mlro", "admin"}:
            raise TmError("rollback needs the MLRO or admin role", 403)
        for other in s.scalars(scoped(TmRule, tenant.id).where(TmRule.rule_key == key, TmRule.mode == "ACTIVE")).all():
            other.mode = "RETIRED"
            other.history = other.history + [{"ts": utcnow().isoformat(), "actor": actor, "from": "ACTIVE", "to": "RETIRED",
                                              "reason": f"rollback to version {version}"}]
        r.approved_by = actor
        note = {"rollback": True}
    elif to == "RETIRED" and frm in ("SHADOW", "ACTIVE", "DRAFT"):
        if role not in {"mlro", "admin"} and actor != r.created_by:
            raise TmError("retiring needs the MLRO or admin role", 403)
    else:
        raise TmError(f"cannot move a rule from {frm} to {to}. Path: DRAFT -> SHADOW -> ACTIVE; ACTIVE -> RETIRED; RETIRED -> ACTIVE (rollback)")
    r.mode = to
    r.history = r.history + [{"ts": utcnow().isoformat(), "actor": actor, "from": frm, "to": to, "reason": reason, **note}]
    audit.record(s, tenant.id, actor, "tm_rule_transition", {"rule_key": key, "version": version, "from": frm, "to": to, "reason": reason, **note})
    s.flush()
    return rule_view(r)


def _live_rules(s, tenant_id: str) -> list[dict]:
    ensure_default_rules(s, tenant_id)
    out = []
    for r in s.scalars(scoped(TmRule, tenant_id).where(TmRule.mode.in_(("ACTIVE", "SHADOW"))).order_by(TmRule.rule_key, TmRule.version)).all():
        out.append({**r.definition, "_version": r.version, "_mode": r.mode})
    return out


# ------------------------------------------------------------------ evaluation, alerts, cases, replay

def _context_maps(s, tenant_id: str) -> dict:
    """One query each for screening and Fraud Hunter status, so a whole-book evaluation does not query per customer."""
    custs = {c.id: c.customer_ref for c in s.scalars(scoped(Customer, tenant_id)).all()}
    latest: dict[str, Screening] = {}
    for scr in s.scalars(scoped(Screening, tenant_id).order_by(Screening.created_at)).all():
        ref = custs.get(scr.customer_id)
        if ref:
            latest[ref] = scr
    fraud = {f.ref: f for f in s.scalars(scoped(FraudApplication, tenant_id)).all()}
    return {"screening": latest, "fraud": fraud}


def _context(maps: dict, ref: str) -> dict:
    scr, fr = maps["screening"].get(ref), maps["fraud"].get(ref)
    return {"screening": {"outcome": scr.outcome, "screening_id": scr.id} if scr else None,
            "fraud_hunter": {"band": fr.band, "status": fr.status} if fr else None,
            "note": "Context from other modules, shown separately. It is not added to the transaction score and never clears or raises one by itself."}


def _evaluate(s, tenant, actor: str, ref: str, rows: list, rules: list, maps: dict, audit_each: bool) -> dict:
    txns = [_as_dict(r) for r in rows]
    result = tm.evaluate(txns, rules, BASE_CURRENCY)
    narrative = tm.narrate(result, txns)
    assert tm.validate_narrative(narrative)
    run = TmRun(id=str(uuid.uuid4()), tenant_id=tenant.id, customer_ref=ref, score=result["score"], band=result["band"],
                inputs=sorted([r.event_id, r.revision] for r in rows), rules=rules,
                result={**result, "narrative": narrative, "context": _context(maps, ref)})
    s.add(run)
    case_id = None
    if result["band"] != "BELOW_ALERT":
        case = s.scalars(scoped(TmCase, tenant.id).where(TmCase.customer_ref == ref, TmCase.status.in_(OPEN_CASE))).first()
        if case is None:
            case = TmCase(id="TM-" + uuid.uuid4().hex[:8].upper(), tenant_id=tenant.id, customer_ref=ref, status="OPEN", run_ids=[], decisions=[])
            s.add(case)
        case.run_ids = case.run_ids + [run.id]
        run.case_id = case_id = case.id
    if audit_each:
        audit.record(s, tenant.id, actor, "tm_evaluation", {"run_id": run.id, "customer_ref": ref, "score": run.score, "band": run.band,
                                                             "case_id": case_id, "rules": [f"{r['key']}@{r['_version']}:{r['_mode']}" for r in rules]})
    return {"run": run, "case_id": case_id}


def evaluate_customer(s, tenant, actor: str, ref: str) -> dict:
    rows = _rows(s, tenant.id, ref)
    if not rows:
        raise TmError("no transactions for this customer", 404)
    out = _evaluate(s, tenant, actor, ref, rows, _live_rules(s, tenant.id), _context_maps(s, tenant.id), True)
    s.flush()
    return run_view(out["run"])


def run_view(run: TmRun) -> dict:
    return {"run_id": run.id, "customer_ref": run.customer_ref, "created_at": run.created_at.isoformat(), "score": run.score, "band": run.band,
            "case_id": run.case_id, **run.result}


def get_run(s, tenant_id: str, run_id: str) -> TmRun:
    r = s.scalars(scoped(TmRun, tenant_id).where(TmRun.id == run_id)).first()
    if r is None:
        raise TmError("not found", 404)
    return r


def replay(s, tenant, actor: str, run_id: str) -> dict:
    run = get_run(s, tenant.id, run_id)
    keys = {(e, rev) for e, rev in run.inputs}
    rows = [r for r in s.scalars(scoped(TmTransaction, tenant.id).where(TmTransaction.customer_ref == run.customer_ref)).all() if (r.event_id, r.revision) in keys]
    again = tm.evaluate([_as_dict(r) for r in rows], run.rules, BASE_CURRENCY, as_of=run.result["as_of"])
    same = (again["score"] == run.score and again["band"] == run.band and
            [(x["rule_key"], x["outcome"]) for x in again["rules"]] == [(x["rule_key"], x["outcome"]) for x in run.result["rules"]])
    audit.record(s, tenant.id, actor, "tm_replay", {"run_id": run_id, "identical": same})
    return {"run_id": run_id, "identical": same, "original": {"score": run.score, "band": run.band},
            "replayed": {"score": again["score"], "band": again["band"]}, "inputs": len(rows)}


def evaluate_all(s, tenant, actor: str) -> dict:
    """Whole-book evaluation in a handful of queries: rules, transactions and context are loaded once."""
    rules = _live_rules(s, tenant.id)
    maps = _context_maps(s, tenant.id)
    by: dict[str, list] = {}
    for r in _rows(s, tenant.id):
        by.setdefault(r.customer_ref, []).append(r)
    out = []
    for ref in sorted(by):
        res = _evaluate(s, tenant, actor, ref, by[ref], rules, maps, False)
        run = res["run"]
        out.append({"customer_ref": ref, "run_id": run.id, "score": run.score, "band": run.band, "case_id": res["case_id"]})
    audit.record(s, tenant.id, actor, "tm_evaluation_batch", {"customers": len(out), "alerts": sum(1 for o in out if o["band"] != "BELOW_ALERT"),
                                                             "runs": [o["run_id"] for o in out], "rules": [f"{r['key']}@{r['_version']}:{r['_mode']}" for r in rules]})
    s.flush()
    return {"evaluated": len(out), "alerts": sum(1 for o in out if o["band"] != "BELOW_ALERT"), "runs": out}


# ------------------------------------------------------------------ cases

def list_cases(s, tenant_id: str, status: str | None = None) -> list[dict]:
    q = scoped(TmCase, tenant_id).order_by(TmCase.created_at.desc())
    if status:
        q = q.where(TmCase.status == status.upper())
    return [{"case_id": c.id, "customer_ref": c.customer_ref, "status": c.status, "runs": len(c.run_ids), "decisions": len(c.decisions)}
            for c in s.scalars(q).all()]


def get_case(s, tenant_id: str, case_id: str) -> dict:
    c = s.scalars(scoped(TmCase, tenant_id).where(TmCase.id == case_id)).first()
    if c is None:
        raise TmError("case not found", 404)
    runs = [run_view(get_run(s, tenant_id, rid)) for rid in c.run_ids]
    return {"case_id": c.id, "customer_ref": c.customer_ref, "status": c.status, "decisions": c.decisions, "runs": runs}


def decide(s, tenant, case_id: str, user: str, role: str, action: str, reason: str) -> dict:
    action = action.upper()
    c = s.scalars(scoped(TmCase, tenant.id).where(TmCase.id == case_id)).first()
    if c is None:
        raise TmError("case not found", 404)
    if role not in DECIDING:
        raise TmError(f"role '{role}' may not decide cases", 403)
    if action not in ("NO_SUSPICION", "ESCALATE"):
        raise TmError("action must be NO_SUSPICION or ESCALATE", 422)
    if len(reason.strip()) < 15:
        raise TmError("reason must be at least 15 characters: name the transactions you relied on", 422)
    if c.status in ("CLOSED", "ESCALATED"):
        raise TmError(f"this case is already {c.status.lower()}")
    if any(d["user"] == user for d in c.decisions):
        raise TmError("you have already decided this case; a second, different reviewer must check it")
    first = not c.decisions
    if not first and role not in CHECKERS:
        raise TmError("the second decision needs the reviewer or MLRO role", 403)
    pending = None if first else c.decisions[0]["action"]
    c.decisions = c.decisions + [{"user": user, "role": role, "action": action, "reason": reason, "ts": utcnow().isoformat()}]
    if action == "ESCALATE":
        c.status = "ESCALATED"
    elif first:
        c.status = "PENDING_SECOND_REVIEW"
    else:
        c.status = "CLOSED" if pending == "NO_SUSPICION" else "ESCALATED"
    audit.record(s, tenant.id, user, "tm_case_decision", {"case_id": c.id, "role": role, "action": action, "reason": reason, "status": c.status})
    s.flush()
    return {"case_id": c.id, "status": c.status, "decisions": c.decisions}


# ------------------------------------------------------------------ backtest and synthetic demo (no data stored)

def backtest(s, tenant, body: dict) -> dict:
    """Try a candidate rule before it goes live. Source 'synthetic' has our labels; 'tenant' uses stored transactions (no labels)."""
    d = body.get("rule")
    errs = tm.validate_rule(d)
    if errs:
        raise TmError("; ".join(errs), 422)
    sweep = body.get("sweep")
    if sweep is not None and (not isinstance(sweep, dict) or not isinstance(sweep.get("values"), list) or not 1 <= len(sweep["values"]) <= 20
                              or sweep.get("param") not in ("threshold", "window_days", "window_hours", "min_out_ratio", "multiplier", "gap_days", "min_amount")):
        raise TmError("sweep must be {param, values[1..20]} with a numeric tunable parameter", 422)
    if body.get("source", "synthetic") == "synthetic":
        data = tm_synth.generate(int(body.get("seed", 7)), 300)
        live = [{**r, "_mode": "ACTIVE"} for r in _live_rules(s, tenant.id) if r["key"] != d["key"]]
        with_c = tm_synth.backtest(data, live + [{**d, "_mode": "ACTIVE"}])
        base = tm_synth.backtest(data, live)
        cand = next(x for x in with_c["per_rule"] if x["rule_key"] == d["key"])
        out = {"source": "synthetic (our labels; own test, not real-world accuracy)", "candidate": cand,
               "overall_without_candidate": base["overall"], "overall_with_candidate": with_c["overall"],
               "redundant": [x for x in with_c["redundant"] if d["key"] in (x["rule"], x["covered_by"])]}
        if sweep:
            out["operating_points"] = tm_synth.sweep(data, d, sweep["param"], sweep["values"])
        return out
    by: dict[str, list] = {}
    for r in _rows(s, tenant.id):
        by.setdefault(r.customer_ref, []).append(_as_dict(r))
    flagged = [ref for ref, tx in by.items() if any(x["outcome"] == "FIRED" for x in tm.evaluate(tx, [{**d, "_mode": "SHADOW"}])["rules"])]
    out = {"source": "tenant transactions (unlabelled)", "customers_evaluated": len(by), "customers_flagged": len(flagged)}
    if sweep:
        rows = []
        for v in sweep["values"]:
            n = sum(any(x["outcome"] == "FIRED" for x in tm.evaluate(tx, [{**d, sweep["param"]: v, "_mode": "SHADOW"}])["rules"]) for tx in by.values())
            rows.append({sweep["param"]: v, "customers_flagged": n})
        out["operating_points"] = rows
    return out
