"""Screening service: sources -> candidates -> evidence -> suppression -> outcome -> case.

The outcome rules that matter most:
* NO_MATCH_FOUND only when every required source is usable (JobHealth COMPLETE).
* An unavailable or stale required source makes the outcome SCREENING_INCOMPLETE,
  even if no candidate was found. Candidates from usable sources are still shown.
* Suppressed or policy-discounted candidates stay in the result, marked, never hidden.
"""

from __future__ import annotations

import hashlib
import threading
import uuid
from collections import Counter, defaultdict
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from amlscreen import names as given_names
from amlscreen.matcher import _PARTICLE_PREFIXES
from amlscreen.normalize import core_tokens
from amlscreen.phonetic import coarse_key, cons_key, translit_key
from amlscreen.similarity import dl_distance

from . import audit, sources
from .db import Case, Customer, Screening, SnapshotRow, Suppression, Tenant, dumps, scoped, utcnow
from .domain import (CandidateState, JobHealth, Outcome, ScreeningRequestIn, SourceRecord, SourceStatus)
from .evidence import ENGINE_VERSION, evaluate
from .identifiers import blind_index, mask, tenant_key, validate
from .policy import TenantPolicy

USABLE = {SourceStatus.OK, SourceStatus.OK_LAST_KNOWN_GOOD, SourceStatus.DATA_STALE}
_ETYPE = {"person": "individual", "organisation": "entity"}


# ---------- candidate index over published snapshots (cached per snapshot set) ----------

MAX_CANDIDATES = 2000       # per query
MAX_QUERY_TOKENS = 12       # name parts considered per query


class _Index:
    def __init__(self, rows: list[SnapshotRow]):
        self.entities: dict[str, list[tuple[str, SourceRecord]]] = defaultdict(list)
        self.keys: dict[str, set[str]] = defaultdict(set)
        self.tok: dict[str, set[str]] = defaultdict(set)      # normalised name part -> entities that have it
        self._halves = None
        self.versions = {r.authority: r.version for r in rows}
        for row in rows:
            for rec in sources.records_of(row):
                self._add(row.authority, rec)

    @classmethod
    def from_records(cls, tagged: list[tuple[str, SourceRecord]]) -> "_Index":
        """Build an index from plain (authority, record) pairs; used by the evaluation harness."""
        self = cls([])
        for authority, rec in tagged:
            self._add(authority, rec)
        return self

    def _add(self, authority: str, rec: SourceRecord) -> None:
        self.entities[rec.entity_ref].append((authority, rec))
        et = _ETYPE.get(rec.entity_type, "individual")
        for n in rec.names:
            for k in self._keys(n.full, et):
                self.keys[k].add(rec.entity_ref)
            for t in core_tokens(n.full, et):
                if len(t) >= 2:
                    self.tok[t].add(rec.entity_ref)
        self._halves = None

    @staticmethod
    def _keys(name: str, et: str) -> set[str]:
        out = set()
        for t in core_tokens(name, et):
            if len(t) >= 2:
                out.add("k:" + translit_key(t))
                out.add("p:" + t[:3])
                c = cons_key(t, True)       # consonant skeleton: finds names written without vowels
                if len(c) >= 2:
                    out.add("c:" + c)
                cs = coarse_key(t)           # k/g/q, d/t, b/p, f/v, s/z merged: Gaddafi ~ Qadhafi ~ Kadhafi
                if len(cs) >= 3:
                    out.add("s:" + cs)
        return out

    def _near(self, token: str) -> list[str]:
        """Known tokens within one typo of a token the lists have never seen.

        One edit can only damage one half of a word, so the other half still matches exactly. Every listed
        token is indexed by its first half and its second half; a lookup is a few dictionary reads and the
        survivors are checked with the real edit distance. No scan over all tokens.
        """
        if self._halves is None:
            self._halves = defaultdict(list)
            for u in self.tok:
                if len(u) >= 4:
                    h = len(u) // 2
                    self._halves["P" + u[:h]].append(u)
                    self._halves["S" + u[h:]].append(u)
        n = len(token)
        probes = set()
        for ln in {n // 2, (n + 1) // 2, (n - 1) // 2, n // 2 + 1}:
            if ln >= 2:
                probes.add("P" + token[:ln])
                probes.add("S" + token[n - ln:])
        seen, out = set(), []
        for k in probes:
            for u in self._halves.get(k, ()):
                if u not in seen:
                    seen.add(u)
                    if abs(len(u) - n) <= 1 and dl_distance(token, u, 1) <= 1:
                        out.append(u)
        return out

    def hits(self, name: str, entity_type: str) -> "Counter[str]":
        """How many index keys each entity shares with the query (before ranking and capping)."""
        et = _ETYPE.get(entity_type, "individual")
        hits: Counter[str] = Counter()
        for k in self._keys(name, et):
            for ref in self.keys.get(k, ()):
                hits[ref] += 1
        for t in core_tokens(name, et)[:MAX_QUERY_TOKENS]:
            for m in given_names.members(t):                    # Bill -> William, Pierre -> Peter ...
                for ref in self.tok.get(m, ()):
                    hits[ref] += 1
            for pre in _PARTICLE_PREFIXES:                      # Alshabaab -> Shabaab, Benali -> Ali, vanderMerwe -> Merwe
                if t.startswith(pre) and len(t) - len(pre) >= 3:
                    for ref in self.tok.get(t[len(pre):], ()):
                        hits[ref] += 1
            if t not in self.tok and len(t) >= 4:               # unseen token: maybe a typo of a listed one
                for u in self._near(t):
                    for ref in self.tok[u]:
                        hits[ref] += 1
        return hits

    def candidates(self, name: str, entity_type: str) -> list[str]:
        """Entities worth scoring, most key hits first, capped so one pathological query cannot cost seconds."""
        return _rank(self.hits(name, entity_type))


def _rank(hits: "Counter[str]") -> list[str]:
    ranked = sorted(hits, key=lambda r: (-hits[r], r))
    return ranked[:MAX_CANDIDATES]


class _Entities:
    """Read-only view over the entity maps of several per-list indexes."""

    def __init__(self, parts: list["_Index"]):
        self._parts = parts

    def get(self, ref: str, default=None):
        out = [x for p in self._parts for x in p.entities.get(ref, ())]
        return out if out else default

    def __getitem__(self, ref: str):
        out = self.get(ref)
        if out is None:
            raise KeyError(ref)
        return out


class _Composite:
    """Several per-list indexes queried as one. Each list is indexed once and shared by every tenant, so the
    sandbox, the playground and any customer tenant do not each hold their own copy of the same 25,000 records."""

    def __init__(self, parts: list["_Index"]):
        self.parts = parts
        self.entities = _Entities(parts)
        self.versions = {a: v for p in parts for a, v in p.versions.items()}

    def candidates(self, name: str, entity_type: str) -> list[str]:
        total: Counter[str] = Counter()
        for p in self.parts:
            total.update(p.hits(name, entity_type))
        return _rank(total)




_INDEX_CACHE: dict[tuple, _Index] = {}
_BUILD_LOCK = threading.Lock()   # one index build at a time: two requests building the same list at once doubled peak memory


def _index_for(rows: list[SnapshotRow]) -> _Composite:
    parts = []
    for r in sorted(rows, key=lambda r: r.id):
        key = (r.id, r.checksum, r.status, r.record_count)
        if key not in _INDEX_CACHE:
            with _BUILD_LOCK:
                if key not in _INDEX_CACHE:      # another request may have built it while this one waited
                    if len(_INDEX_CACHE) > 12:   # old snapshots of a list are dropped, not accumulated
                        _INDEX_CACHE.clear()
                    _INDEX_CACHE[key] = _Index([r])
        parts.append(_INDEX_CACHE[key])
    return _Composite(parts)


# ---------- customers ----------

def upsert_customer(s: Session, tenant: Tenant, req: ScreeningRequestIn) -> Customer:
    key = tenant_key(tenant)
    ids = []
    for i in req.identifiers:
        valid, kind = validate(i.type, i.issuer, i.value)
        ids.append({"type": i.type, "issuer": i.issuer.upper(), "masked": mask(i.value),
                    "bidx": blind_index(key, i.type, i.issuer, i.value), "verified": i.verified,
                    "format_valid": valid, "format_kind": kind})
    c = s.scalars(scoped(Customer, tenant.id).where(Customer.customer_ref == req.customer_ref)).first()
    if c is None:
        c = Customer(tenant_id=tenant.id, customer_ref=req.customer_ref)
        s.add(c)
    c.entity_type, c.name, c.dob, c.nationality = req.entity_type, req.name, req.dob, req.nationality
    c.identifiers, c.monitored, c.dob_verified = ids, req.monitor, req.dob_verified
    c.fingerprint = hashlib.sha256(dumps([c.entity_type, c.name, c.dob, c.nationality,
                                          sorted(i["bidx"] for i in ids), req.dob_verified]).encode()).hexdigest()[:32]
    s.flush()
    return c


def designation_fp(tagged: list[tuple[str, SourceRecord]]) -> str:
    """Fingerprint of the listed person's IDENTITY data (names, dates of birth, nationalities,
    identifiers). A false-positive decision rests on identity evidence, so a change there
    re-opens the question. A status change (e.g. one authority delisting) does not: the
    customer is still a different person."""
    blob = dumps(sorted({dumps([n.full for n in r.names]) + dumps([d.value for d in r.dobs])
                         + dumps(sorted(r.nationalities)) + dumps([i.model_dump() for i in r.identifiers])
                         for _, r in tagged}))
    return hashlib.sha256(blob.encode()).hexdigest()[:32]


# ---------- the screening run ----------

def run(s: Session, tenant: Tenant, customer: Customer, *, trigger: str, actor: str,
        policy: TenantPolicy | None = None,
        snapshot_ids: dict[str, int] | None = None, only_entities: set[str] | None = None,
        idempotency_key: str | None = None, persist: bool = True, open_case: bool = True) -> Screening:
    policy = policy or TenantPolicy(**tenant.policy)
    key = tenant_key(tenant)

    # 1. Sources: health per required authority (or the exact snapshots, when replaying).
    views, rows = [], []
    for req in policy.required_sources:
        if snapshot_ids is not None:
            sid = snapshot_ids.get(req.authority)
            row = s.get(SnapshotRow, sid) if sid else None
            from .domain import SourceView
            v = SourceView(authority=req.authority, kind="replay", status=SourceStatus.OK if row else SourceStatus.SOURCE_UNAVAILABLE,
                           snapshot_version=row.version if row else None, published_at=row.published_at if row else None,
                           detail="replay of the snapshot used originally" if row else "source was unavailable in the original run")
        else:
            v, row = sources.view(s, req.authority, req.max_age_hours)
        views.append(v)
        if row is not None and v.status in USABLE:
            rows.append(row)
    job = JobHealth.COMPLETE if all(v.status in (SourceStatus.OK, SourceStatus.OK_LAST_KNOWN_GOOD) for v in views) \
        else JobHealth.SCREENING_INCOMPLETE

    # 2. Candidates.
    idx = _index_for(rows)
    subject = {"name": customer.name, "entity_type": customer.entity_type, "dob": customer.dob,
               "dob_verified": customer.dob_verified, "nationality": customer.nationality, "identifiers": customer.identifiers}
    cands = []
    for ent in idx.candidates(customer.name, customer.entity_type):
        if only_entities is not None and ent not in only_entities:
            continue
        tagged = [(a, r) for a, r in idx.entities[ent]
                  if r.category in policy.categories and r.entity_type == customer.entity_type]
        if not tagged:
            continue
        c = evaluate(subject, tagged, idx.versions, policy, key)
        if c is None:
            continue
        # 3. Suppression: scoped to customer x entity x designations x policy, expiring, invalidated on change.
        if c.alertable and customer.id is not None:
            sup = s.scalars(scoped(Suppression, tenant.id).where(
                Suppression.customer_id == customer.id, Suppression.entity_ref == ent,
                Suppression.invalidated_at.is_(None))).first()
            if sup:
                exp = sup.expires_at if sup.expires_at.tzinfo else sup.expires_at.replace(tzinfo=utcnow().tzinfo)
                changed = []
                if sup.customer_fp != customer.fingerprint:
                    changed.append("customer data changed")
                if sup.designation_fp != designation_fp(tagged):
                    changed.append("listing changed")
                if sup.policy_version != policy.version():
                    changed.append("policy changed")
                if exp < utcnow():
                    changed.append("suppression expired")
                if changed:
                    sup.invalidated_at, sup.invalidated_reason = utcnow(), "; ".join(changed)
                    audit.record(s, tenant.id, "system", "suppression_invalidated",
                                 {"suppression_id": sup.id, "entity_ref": ent, "reason": sup.invalidated_reason})
                else:
                    c.alertable = False
                    c.suppressed_by = f"suppression #{sup.id} (case {sup.case_id}, expires {exp.date()})"
        cands.append(c)
    order = {CandidateState.STRONG_MATCH_PENDING_REVIEW: 0, CandidateState.POTENTIAL_MATCH: 1,
             CandidateState.INSUFFICIENT_INFORMATION: 2, CandidateState.LIKELY_DIFFERENT_PERSON: 3}
    cands.sort(key=lambda c: (not c.alertable, order[c.state], -c.name_similarity, c.entity_ref))

    alertable = [c for c in cands if c.alertable]
    if job != JobHealth.COMPLETE:
        outcome = Outcome.SCREENING_INCOMPLETE
    elif alertable:
        outcome = Outcome.ALERT
    else:
        outcome = Outcome.NO_MATCH_FOUND

    result = {"sources": [v.model_dump(mode="json") for v in views],
              "candidates": [c.model_dump(mode="json") for c in cands],
              "coverage": {"required": policy.authorities(), "categories": policy.categories},
              "note": ("NO_MATCH_FOUND means no candidate within the completed scope above; "
                       "it is not a statement that the customer carries no financial-crime risk.")}
    scr = Screening(id=str(uuid.uuid4()), tenant_id=tenant.id, customer_id=customer.id or 0, trigger=trigger,
                    job_health=job.value, outcome=outcome.value, policy_version=policy.version(),
                    policy=policy.model_dump(), snapshot_ids={r.authority: r.id for r in rows},
                    result=result, engine_version=ENGINE_VERSION, idempotency_key=idempotency_key)
    if not persist:
        return scr
    s.add(scr)
    s.flush()
    audit.record(s, tenant.id, actor, "screened", {
        "screening_id": scr.id, "customer_ref": customer.customer_ref, "trigger": trigger,
        "job_health": job.value, "outcome": outcome.value, "policy_version": scr.policy_version,
        "snapshots": {v.authority: v.snapshot_version for v in views},
        "candidates": [(c.entity_ref, c.state.value, c.name_similarity, c.alertable, c.auto_decision) for c in cands]})
    for c in cands:
        if c.auto_decision:
            audit.record(s, tenant.id, f"policy:{policy.version()}", "auto_decision",
                         {"screening_id": scr.id, "entity_ref": c.entity_ref, "decision": c.auto_decision.value,
                          "reason": c.auto_decision_reason, "evidence": [f.id for f in c.evidence if f.points < 0]})
    if alertable and open_case:
        case = open_case_for(s, tenant, scr, alertable, actor, policy)
        scr.result = {**scr.result, "case_id": case.id}
    return scr


def next_case_id(s: Session, tenant_id: str) -> str:
    n = s.scalar(select(func.count()).select_from(Case).where(Case.tenant_id == tenant_id)) or 0
    return f"{tenant_id[:3].upper()}-{n + 1:04d}"


def open_case_for(s: Session, tenant: Tenant, scr: Screening, cands, actor: str, policy: TenantPolicy,
                  kind: str = "SCREENING_ALERT", note: str = "") -> Case:
    # Dedupe: an open case for the same customer and the same entities is reused.
    ents = sorted(c.entity_ref for c in cands)
    for existing in s.scalars(scoped(Case, tenant.id).where(
            Case.status.in_(["OPEN", "PENDING_SECOND_REVIEW", "ESCALATED", "CLOSED"]))).all():
        prev = s.get(Screening, existing.screening_id)
        if not (prev and prev.customer_id == scr.customer_id and existing.kind == kind
                and sorted(i["entity_ref"] for i in existing.items) == ents):
            continue
        known_match = existing.status == "CLOSED" and all(i["final"] == "CONFIRMED_MATCH" for i in existing.items)
        if existing.status != "CLOSED" or known_match:
            # Open case: reuse it. Confirmed match: already known; point to that case instead of re-alerting.
            audit.record(s, tenant.id, actor, "case_deduplicated", {"case_id": existing.id, "screening_id": scr.id,
                                                                    "reason": "known_match" if known_match else "open_case"})
            return existing
    case = Case(id=next_case_id(s, tenant.id), tenant_id=tenant.id, screening_id=scr.id, kind=kind, status="OPEN",
                items=[{"entity_ref": c.entity_ref, "state": c.state.value,
                        "dual_control": bool(policy.dual_control_on_strong and c.state == CandidateState.STRONG_MATCH_PENDING_REVIEW),
                        "decisions": [], "final": None} for c in cands], note=note)
    s.add(case)
    s.flush()
    audit.record(s, tenant.id, actor, "case_opened", {"case_id": case.id, "screening_id": scr.id, "kind": kind,
                                                      "entities": ents})
    return case


def suppression_expiry(policy: TenantPolicy):
    return utcnow() + timedelta(days=policy.suppression_days)
