"""HTTP API (/v1) and server-rendered analyst UI (/ui).

Auth: API key per user (`X-API-Key` header for the API; an httpOnly cookie for the UI).
Keys are stored as SHA-256 hashes. The key decides tenant, user and role, so a client
can never pick another tenant. Unknown and other-tenant objects both return 404.
No personal data in URLs: screening input travels in POST bodies only.
"""

from __future__ import annotations

import re

import hashlib
import os
from contextlib import contextmanager
from pathlib import Path

from .mcp_http import install_mcp
from . import assist_report, policy_qa as policy_qa_mod
from fastapi import Depends, FastAPI, Form, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field
from sqlalchemy import select

import threading

from . import tm_api, registry, audit, reports as reports_mod, cases as cases_mod, fraud, fraud_demo, fraud_store, monitoring, public, screening, sources
from .apidocs import install_docs
from .assist import ENGINE as ASSIST_ENGINE, summarise, with_assist
from .db import ApiKey, AuditEvent, Case, Customer, Screening, SnapshotRow, Tenant, make_engine, make_sessionmaker, scoped
from .evidence import ENGINE_VERSION
from .domain import Candidate, ScreeningRequestIn, Snapshot
from .i18n import t as translate
from .policy import TenantPolicy
from .security import install_security

ROOT = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(ROOT / "templates"))


def _listdate(v):
    """Show a list version as one date format (YYYY-MM-DD) whatever the authority publishes (ISO, US MM/DD/YYYY)."""
    if not v:
        return "—"
    m = re.match(r"^(\d{4}-\d{2}-\d{2})", str(v))
    if m:
        return "list dated " + m.group(1)
    m = re.match(r"^(\d{2})/(\d{2})/(\d{4})$", str(v))
    if m:
        return f"list dated {m.group(3)}-{m.group(1)}-{m.group(2)}"
    return str(v)


templates.env.filters["listdate"] = _listdate

ROLE_RANK = {"auditor": 0, "analyst": 1, "reviewer": 2, "mlro": 3, "admin": 4}


class DecisionIn(BaseModel):
    entity_ref: str
    action: str = Field(pattern="^(CONFIRMED_MATCH|FALSE_POSITIVE|ESCALATE)$")
    reason: str = Field(min_length=1, max_length=2000)


class ReportDraftIn(BaseModel):
    destination: str = Field(default="FIU-SE-FILE-MOCK", max_length=30)


class ReportEditIn(BaseModel):
    narrative: str | None = Field(default=None, max_length=20000)
    destination: str | None = Field(default=None, max_length=30)
    grounds: str | None = Field(default=None, max_length=2000)


class BatchScreeningIn(BaseModel):
    items: list[dict] = Field(min_length=1, max_length=200)


class ApproveIn(BaseModel):
    reason: str = Field(min_length=15)


class AvailabilityIn(BaseModel):
    available: bool
    note: str = ""



class FraudDirector(BaseModel):
    name: str = Field(max_length=200)
    birth_year: int | None = Field(None, ge=1900, le=2100)


class FraudIn(BaseModel):
    customer_ref: str = Field(min_length=1, max_length=128)
    name: str | None = Field(None, max_length=200)          # only its last word is used, as a household hint; never stored
    entity_type: str = Field("person", pattern="^(person|organisation)$")
    phone: str | None = Field(None, max_length=40)
    email: str | None = Field(None, max_length=200)
    address: str | None = Field(None, max_length=300)
    iban: str | None = Field(None, max_length=40)
    device_id: str | None = Field(None, max_length=128)
    ip: str | None = Field(None, max_length=64)
    company_no: str | None = Field(None, max_length=32)
    directors: list[FraudDirector] = Field(default_factory=list, max_length=20)
    country: str | None = Field(None, min_length=2, max_length=2)
    company_age_days: int | None = Field(None, ge=0, le=100000)
    sanctions_outcome: str | None = None


class FraudOutcomeIn(BaseModel):
    status: str = Field(pattern="^(CONFIRMED_FRAUD|CLEARED)$")
    contribute_group: str | None = None
    reason: str = "CONFIRMED_FRAUD"


class DisputeIn(BaseModel):
    note: str = Field(min_length=5, max_length=1000)


class ResolveIn(BaseModel):
    uphold: bool


class Ctx:
    def __init__(self, tenant: Tenant, user: str, role: str):
        self.tenant, self.user, self.role = tenant, user, role


def create_app(database_url: str | None = None) -> FastAPI:
    engine = make_engine(database_url)
    Session = make_sessionmaker(engine)
    app = FastAPI(title="AML Nexus API", version="0.1.0",
                  description="Explainable sanctions/PEP screening with review, audit and list-change handling. "
                              "Prototype on synthetic data plus official public lists; not certified, not production-ready.")
    app.state.Session = Session
    install_security(app)
    install_docs(app)
    install_mcp(app, Session)

    if public.enabled():
        with Session.begin() as s0:
            public.ensure_public_tenants(s0)
            from .db import TmTransaction
            if s0.scalars(scoped(TmTransaction, public.PLAYGROUND).limit(1)).first() is None:
                public.seed_playground_transactions(s0, s0.get(Tenant, public.PLAYGROUND))

    def warm_up():
        """Build the candidate index once at start-up so the first visitor doesn't pay for it."""
        try:
            with Session.begin() as s1:
                for t in s1.query(Tenant).all():
                    from .db import Customer as C
                    c = C(tenant_id=t.id, customer_ref="warmup", entity_type="person", name="Warm Up",
                          identifiers=[], monitored=False, fingerprint="", dob_verified=False)
                    screening.run(s1, t, c, trigger="warmup", actor="system", persist=False)
        except Exception:   # warm-up is best effort
            pass

    app.router.on_startup.append(lambda: threading.Thread(target=warm_up, daemon=True).start())

    @contextmanager
    def tx():
        with Session.begin() as s:
            yield s

    def auth(s, key: str | None) -> Ctx:
        if not key:
            raise HTTPException(401, "missing API key")
        row = s.get(ApiKey, hashlib.sha256(key.encode()).hexdigest())
        if row is None:
            raise HTTPException(401, "invalid API key")
        return Ctx(s.get(Tenant, row.tenant_id), row.user, row.role)

    def need(ctx: Ctx, *roles: str):
        if ctx.role not in roles:
            raise HTTPException(403, f"role '{ctx.role}' cannot do this")

    def screening_view(s, ctx: Ctx, scr: Screening) -> dict:
        cust = s.get(Customer, scr.customer_id)
        case = s.scalars(scoped(Case, ctx.tenant.id).where(Case.screening_id == scr.id)).first()
        return {"screening_id": scr.id, "customer_ref": cust.customer_ref if cust else None, "trigger": scr.trigger,
                "created_at": scr.created_at.isoformat(), "job_health": scr.job_health, "outcome": scr.outcome,
                "policy_version": scr.policy_version, "engine_version": scr.engine_version,
                **with_assist(scr.result, cust.name if cust else ""),
                "case_id": scr.result.get("case_id") or (case.id if case else None)}

    # ------------------------------------------------------------------ API
    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.post("/v1/screenings", status_code=201)
    def create_screening(req: ScreeningRequestIn, x_api_key: str | None = Header(None),
                         idempotency_key: str | None = Header(None)):
        with tx() as s:
            ctx = auth(s, x_api_key)
            need(ctx, "analyst", "reviewer", "mlro", "admin")
            if idempotency_key:
                prev = s.scalars(scoped(Screening, ctx.tenant.id).where(Screening.idempotency_key == idempotency_key)).first()
                if prev:
                    return screening_view(s, ctx, prev)
            cust = screening.upsert_customer(s, ctx.tenant, req)
            scr = screening.run(s, ctx.tenant, cust, trigger="onboarding", actor=ctx.user, idempotency_key=idempotency_key)
            return screening_view(s, ctx, scr)

    @app.post("/v1/screenings/batch")
    def create_screening_batch(body: BatchScreeningIn, x_api_key: str | None = Header(None),
                               idempotency_key: str | None = Header(None)):
        """Screen up to 200 customers in one call. One bad item never stops the others; the reconciliation always balances."""
        from pydantic import ValidationError
        with tx() as s:
            ctx = auth(s, x_api_key)
            need(ctx, "analyst", "reviewer", "mlro", "admin")
            items, outcomes = [], {}
            counts = {"received": len(body.items), "screened": 0, "replayed": 0, "rejected": 0, "failed": 0}
            for n, raw in enumerate(body.items):
                try:
                    req = ScreeningRequestIn(**raw)
                except (ValidationError, TypeError) as e:
                    counts["rejected"] += 1
                    msg = "; ".join(f"{'.'.join(str(x) for x in er['loc'])}: {er['msg']}" for er in e.errors()[:3]) if isinstance(e, ValidationError) else "item must be an object"
                    items.append({"index": n, "customer_ref": raw.get("customer_ref") if isinstance(raw, dict) else None,
                                  "status": "REJECTED", "reason": msg})
                    continue
                key = f"{idempotency_key}:{req.customer_ref}" if idempotency_key else None
                try:
                    with s.begin_nested():
                        prev = s.scalars(scoped(Screening, ctx.tenant.id).where(Screening.idempotency_key == key)).first() if key else None
                        if prev:
                            scr, status = prev, "REPLAYED"
                        else:
                            cust = screening.upsert_customer(s, ctx.tenant, req)
                            scr, status = screening.run(s, ctx.tenant, cust, trigger="onboarding", actor=ctx.user, idempotency_key=key), "SCREENED"
                    counts["replayed" if status == "REPLAYED" else "screened"] += 1
                    outcomes[scr.outcome] = outcomes.get(scr.outcome, 0) + 1
                    items.append({"index": n, "customer_ref": req.customer_ref, "status": status, "screening_id": scr.id,
                                  "outcome": scr.outcome, "case_id": scr.result.get("case_id")})
                except Exception as e:   # one failing item must not abort the batch; the failure is reported, never hidden
                    counts["failed"] += 1
                    items.append({"index": n, "customer_ref": req.customer_ref, "status": "FAILED", "reason": type(e).__name__})
            audit.record(s, ctx.tenant.id, ctx.user, "batch_screening", {**counts, "outcomes": outcomes})
            return {"reconciliation": counts, "balanced": counts["received"] == sum(v for k, v in counts.items() if k != "received"),
                    "outcomes": outcomes, "engine_version": ENGINE_VERSION,
                    "policy_version": TenantPolicy(**ctx.tenant.policy).version(), "items": items}

    @app.get("/v1/screenings/{sid}")
    def get_screening(sid: str, x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = auth(s, x_api_key)
            scr = s.scalars(scoped(Screening, ctx.tenant.id).where(Screening.id == sid)).first()
            if scr is None:
                raise HTTPException(404, "not found")
            return screening_view(s, ctx, scr)

    @app.post("/v1/screenings/{sid}/replay")
    def replay(sid: str, x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = auth(s, x_api_key)
            try:
                return monitoring.replay(s, ctx.tenant, sid, ctx.user)
            except LookupError:
                raise HTTPException(404, "not found")

    @app.get("/v1/cases")
    def list_cases(status: str | None = None, x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = auth(s, x_api_key)
            q = scoped(Case, ctx.tenant.id).order_by(Case.created_at.desc())
            if status:
                q = q.where(Case.status == status.upper())
            return [{"case_id": c.id, "kind": c.kind, "status": c.status, "screening_id": c.screening_id,
                     "items": [{"entity_ref": i["entity_ref"], "state": i["state"], "final": i["final"]} for i in c.items]}
                    for c in s.scalars(q).all()]

    def case_view(s, ctx, case: Case) -> dict:
        scr = s.get(Screening, case.screening_id)
        cust = s.get(Customer, scr.customer_id)
        cands = {c["entity_ref"]: Candidate(**c) for c in scr.result["candidates"]}
        items = []
        for i in case.items:
            c = cands.get(i["entity_ref"])
            items.append({**i, "candidate": c.model_dump(mode="json") if c else None,
                          "assist": summarise(c, cust.name) if c else None})
        rep = s.scalars(scoped(reports_mod.FilingReport, ctx.tenant.id).where(reports_mod.FilingReport.case_id == case.id)
                        .order_by(reports_mod.FilingReport.version.desc())).first()
        return {"case_id": case.id, "kind": case.kind, "status": case.status, "note": case.note, "report_id": rep.id if rep else None,
                "screening_id": case.screening_id, "customer": {"customer_ref": cust.customer_ref, "name": cust.name,
                                                               "dob": cust.dob, "nationality": cust.nationality,
                                                               "identifiers": [{k: v for k, v in i.items() if k != "bidx"}
                                                                               for i in cust.identifiers]},
                "sources": scr.result["sources"], "items": items}

    @app.get("/v1/cases/{cid}")
    def get_case(cid: str, x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = auth(s, x_api_key)
            try:
                return case_view(s, ctx, cases_mod.get_case(s, ctx.tenant.id, cid))
            except cases_mod.CaseError:
                raise HTTPException(404, "not found")

    @app.post("/v1/cases/{cid}/decisions")
    def decide(cid: str, body: DecisionIn, x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = auth(s, x_api_key)
            try:
                case = cases_mod.decide(s, ctx.tenant, cid, body.entity_ref, ctx.user, ctx.role, body.action, body.reason)
            except cases_mod.CaseError as e:
                raise HTTPException(404 if "not found" in str(e) else 409, str(e))
            return {"case_id": case.id, "status": case.status, "items": case.items}

    # ---- mock regulatory filing (simulation only: nothing is ever sent to an authority)
    def report_call(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except reports_mod.ReportError as e:
            raise HTTPException(404 if "not found" in str(e) else 409, str(e))

    @app.post("/v1/cases/{cid}/report", status_code=201, tags=["mock filing"])
    def draft_report(cid: str, body: ReportDraftIn | None = None, x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = auth(s, x_api_key)
            r = report_call(reports_mod.draft, s, ctx.tenant, cid, ctx.user, ctx.role, (body or ReportDraftIn()).destination)
            return reports_mod.view(r)

    @app.get("/v1/reports", tags=["mock filing"])
    def list_reports(status: str | None = None, x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = auth(s, x_api_key)
            return [{"report_id": r.id, "case_id": r.case_id, "version": r.version, "report_type": r.report_type,
                     "status": r.status, "clock": reports_mod.clock(r), "destination": r.destination, "mock": True}
                    for r in reports_mod.list_reports(s, ctx.tenant, status)]

    @app.get("/v1/reports/export", tags=["mock filing"])
    def export_reports(since: str | None = None, until: str | None = None, x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = auth(s, x_api_key)
            rs = reports_mod.list_reports(s, ctx.tenant, None, since, until)
            return {"notice": reports_mod.SIM, "count": len(rs), "since": since, "until": until,
                    "reports": [reports_mod.pack(s, ctx.tenant, r.id) for r in rs]}

    @app.get("/v1/reports/{rid}", tags=["mock filing"])
    def get_report(rid: str, x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = auth(s, x_api_key)
            return reports_mod.view(report_call(reports_mod.get_report, s, ctx.tenant.id, rid))

    @app.patch("/v1/reports/{rid}", tags=["mock filing"])
    def edit_report(rid: str, body: ReportEditIn, x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = auth(s, x_api_key)
            return reports_mod.view(report_call(reports_mod.edit, s, ctx.tenant, rid, ctx.user, ctx.role,
                                                body.narrative, body.destination, body.grounds))

    @app.post("/v1/reports/{rid}/approve", tags=["mock filing"])
    def approve_report(rid: str, x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = auth(s, x_api_key)
            return reports_mod.view(report_call(reports_mod.approve, s, ctx.tenant, rid, ctx.user, ctx.role))

    @app.post("/v1/reports/{rid}/submit", tags=["mock filing"])
    def submit_report(rid: str, x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = auth(s, x_api_key)
            return reports_mod.view(report_call(reports_mod.submit_mock, s, ctx.tenant, rid, ctx.user, ctx.role))

    @app.post("/v1/reports/{rid}/refile", status_code=201, tags=["mock filing"])
    def refile_report(rid: str, x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = auth(s, x_api_key)
            return reports_mod.view(report_call(reports_mod.refile, s, ctx.tenant, rid, ctx.user, ctx.role))

    @app.get("/v1/reports/{rid}/pack", tags=["mock filing"])
    def report_pack(rid: str, x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = auth(s, x_api_key)
            return report_call(reports_mod.pack, s, ctx.tenant, rid)

    @app.get("/v1/sources")
    def list_sources(x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = auth(s, x_api_key)
            pol = TenantPolicy(**ctx.tenant.policy)
            return [sources.view(s, r.authority, r.max_age_hours)[0].model_dump(mode="json") for r in pol.required_sources]

    @app.get("/v1/policy")
    def get_policy(x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = auth(s, x_api_key)
            pol = TenantPolicy(**ctx.tenant.policy)
            return {"version": pol.version(), **pol.model_dump()}

    @app.get("/v1/audit")
    def audit_log(limit: int = 100, x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = auth(s, x_api_key)
            need(ctx, "auditor", "mlro", "admin")
            ok, msg = audit.verify(s, ctx.tenant.id)
            rows = s.scalars(select(AuditEvent).where(AuditEvent.tenant_id == ctx.tenant.id)
                             .order_by(AuditEvent.id.desc()).limit(min(limit, 1000))).all()
            return {"chain_ok": ok, "chain": msg, "events": [{"id": r.id, "ts": r.ts, "actor": r.actor, "event": r.event,
                                                             "data": r.data, "hash": r.hash[:12]} for r in rows]}

    # ---- reference-data administration (admin role; affects shared reference data) ----
    @app.post("/v1/admin/snapshots")
    def upload_snapshot(snap: Snapshot, x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = auth(s, x_api_key)
            need(ctx, "admin")
            try:
                res = sources.ingest(s, snap, actor=f"{ctx.tenant.id}/{ctx.user}")
            except ValueError as e:
                raise HTTPException(422, str(e))
            res["monitoring"] = monitoring.on_list_change(s, res, snap.authority)
            return res

    @app.post("/v1/admin/snapshots/{snap_id}/approve")
    def approve(snap_id: int, body: ApproveIn, x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = auth(s, x_api_key)
            need(ctx, "admin", "mlro")
            try:
                res = sources.approve_quarantined(s, snap_id, f"{ctx.tenant.id}/{ctx.user}", body.reason)
            except ValueError as e:
                raise HTTPException(409, str(e))
            res["monitoring"] = monitoring.on_list_change(s, res, s.get(SnapshotRow, snap_id).authority)
            return res

    @app.post("/v1/admin/sources/{authority}/availability")
    def availability(authority: str, body: AvailabilityIn, x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = auth(s, x_api_key)
            need(ctx, "admin")
            sources.set_availability(s, authority, body.available, f"{ctx.tenant.id}/{ctx.user}", body.note)
            return {"authority": authority, "available": body.available}

    tm_api.install_tm(app, tx, auth, need)

    # ------------------------------------------------------------------ UI
    def ui_ctx(request: Request):
        key = request.cookies.get("nx_key")
        lang = request.cookies.get("nx_lang", "en")
        return key, lang

    def render(request, name, lang, **kw):
        return templates.TemplateResponse(request, name, {"t": lambda k: translate(k, lang), "lang": lang, **kw})

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def landing(request: Request):
        _, lang = ui_ctx(request)
        return render(request, "landing.html", lang, public=public.enabled(),
                      keys=public.PLAYGROUND_KEYS, sources=public.real_sources())

    @app.get("/privacy", response_class=HTMLResponse, include_in_schema=False)
    def privacy(request: Request):
        _, lang = ui_ctx(request)
        return render(request, "privacy.html", lang)

    class _Sandbox(BaseModel):
        name: str = Field(min_length=2, max_length=200)
        entity_type: str = Field(default="person", pattern="^(person|organisation)$")
        dob: str | None = Field(default=None, pattern=r"^\d{4}(-\d{2}-\d{2})?$")
        nationality: str | None = Field(default=None, pattern="^[A-Z]{2}$")

    def _sandbox_req(name, entity_type, dob, nationality) -> ScreeningRequestIn:
        return ScreeningRequestIn(customer_ref="sandbox", name=name, entity_type=entity_type, dob=dob or None,
                                  nationality=(nationality or "").upper() or None, monitor=False)

    def _sandbox_aliases(body: dict) -> dict:
        """Also accept the camelCase shape common in onboarding APIs (firstName, lastName, birthDate)."""
        b = dict(body)
        if not b.get("name"):
            parts = [b.get("fullName")] if b.get("fullName") else [b.get("firstName"), b.get("lastName")]
            b["name"] = " ".join(str(p) for p in parts if p)
        if not b.get("dob") and b.get("birthDate"):
            b["dob"] = b["birthDate"]
        if not b.get("entity_type") and b.get("type"):
            b["entity_type"] = {"individual": "person", "company": "organisation"}.get(str(b["type"]).lower(), b["type"])
        return {k: b[k] for k in ("name", "entity_type", "dob", "nationality") if b.get(k) is not None}

    @app.post("/v1/sandbox/screenings", tags=["public sandbox"])
    def sandbox_api(body: dict):
        """Public, no key. Screens a name against the official lists loaded on this server.
        Nothing about the input is stored. Rate-limited per client. Not a compliance decision."""
        if not public.enabled():
            raise HTTPException(404, "not found")
        body = _sandbox_aliases(body)
        try:
            b = _Sandbox(**body)
            req = _sandbox_req(b.name, b.entity_type, b.dob, b.nationality)
        except Exception:
            raise HTTPException(422, "Send a JSON body with name (required, 2-200 characters) and entity_type "
                                     "('person' or 'organisation'). dob (YYYY-MM-DD) and nationality (2-letter code) are optional.")
        with tx() as s:
            return public.sandbox_screen(s, req)

    # ---- Fraud Hunter (docs/FRAUD_HUNTER.md): link analysis, shared markers, risk signals
    @app.post("/v1/fraud/assessments", status_code=201, tags=["fraud hunter"])
    def fraud_assess(req: FraudIn, x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = auth(s, x_api_key)
            need(ctx, "analyst", "reviewer", "mlro", "admin")
            return fraud_store.assess_and_store(s, ctx.tenant, ctx.user, req.model_dump(exclude={"sanctions_outcome"}),
                                                sanctions_outcome=req.sanctions_outcome)

    @app.get("/v1/companies/{country}/{company_no}", tags=["company lookup"])
    def company_lookup(country: str, company_no: str, x_api_key: str | None = Header(None)):
        """Open-register lookup (NO Brreg, FI PRH). Feeds the company-age signal in Fraud Hunter."""
        with tx() as s:
            ctx = auth(s, x_api_key)
            need(ctx, "analyst", "reviewer", "mlro", "admin")
        try:
            return registry.lookup(country, company_no)
        except registry.RegistryError as e:
            raise HTTPException(422 if "invalid" in str(e) or "supported" in str(e) else 502, str(e))

    @app.post("/v1/fraud/applications/{ref}/outcome", tags=["fraud hunter"])
    def fraud_outcome(ref: str, body: FraudOutcomeIn, x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = auth(s, x_api_key)
            need(ctx, "reviewer", "mlro", "admin")
            try:
                return fraud_store.record_outcome(s, ctx.tenant, ctx.user, ref, body.status, body.contribute_group, body.reason)
            except KeyError:
                raise HTTPException(404, "application not found")
            except PermissionError as e:
                raise HTTPException(403, str(e))
            except ValueError as e:
                raise HTTPException(422, str(e))

    @app.post("/v1/fraud/markers/{marker_id}/dispute", tags=["fraud hunter"])
    def fraud_dispute(marker_id: int, body: DisputeIn, x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = auth(s, x_api_key)
            need(ctx, "reviewer", "mlro", "admin")
            try:
                return fraud_store.dispute_marker(s, ctx.tenant, ctx.user, marker_id, body.note)
            except KeyError:
                raise HTTPException(404, "marker not found")

    @app.post("/v1/fraud/markers/{marker_id}/resolve", tags=["fraud hunter"])
    def fraud_resolve(marker_id: int, body: ResolveIn, x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = auth(s, x_api_key)
            need(ctx, "mlro", "admin")
            try:
                return fraud_store.resolve_marker(s, ctx.tenant, ctx.user, marker_id, body.uphold)
            except KeyError:
                raise HTTPException(404, "marker not found or not yours to resolve")

    @app.post("/v1/admin/fraud/groups/{group_id}/members/{tenant_id}", tags=["fraud hunter"])
    def fraud_group_member(group_id: str, tenant_id: str, x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = auth(s, x_api_key)
            need(ctx, "admin")
            if s.get(Tenant, tenant_id) is None:
                raise HTTPException(404, "tenant not found")
            fraud_store.add_member(s, group_id, tenant_id)
            audit.record(s, ctx.tenant.id, ctx.user, "fraud.group_member_added", {"group": group_id, "tenant": tenant_id})
            return {"group": group_id, "tenant": tenant_id}

    @app.post("/v1/sandbox/fraud", tags=["public sandbox"])
    def fraud_sandbox(body: dict):
        """Public, no key. Assesses fictional-style input against a fictional book. Nothing is stored."""
        if not public.enabled():
            raise HTTPException(404, "not found")
        try:
            clean = {k: body.get(k) for k in fraud_demo.FIELDS if body.get(k) not in (None, "")}
            return fraud_demo.assess_demo(clean)
        except Exception as e:
            raise HTTPException(422, str(e).splitlines()[0])

    @app.get("/monitor", response_class=HTMLResponse, include_in_schema=False)
    def monitor_page(request: Request, preset: str = "", customer: str = ""):
        _, lang = ui_ctx(request)
        book = tm_api.demo_book()
        ev, err = None, ""
        if preset or customer:
            try:
                ev = tm_api.demo_evaluate(customer[:10] or None, preset[:30] or None)
            except tm_api.TmError as e:
                err = str(e)
        return render(request, "monitor.html", lang, ev=ev, err=err, summary=book["summary"], presets=book["presets"],
                      rules=book["rules"], preset=preset)

    @app.get("/fraud-demo", response_class=HTMLResponse, include_in_schema=False)
    def fraud_demo_page(request: Request, preset: str = ""):
        _, lang = ui_ctx(request)
        if not public.enabled():
            raise HTTPException(404)
        pr = fraud_demo.presets()
        vals = {k: v for k, v in pr.get(preset, {}).items() if k != "label"}
        return render(request, "fraud_demo.html", lang, r=None, v=vals, presets=pr, preset=preset)

    @app.post("/fraud-demo", response_class=HTMLResponse, include_in_schema=False)
    def fraud_demo_submit(request: Request, name: str = Form(""), phone: str = Form(""), email: str = Form(""),
                          address: str = Form(""), iban: str = Form(""), device_id: str = Form(""), ip: str = Form(""),
                          company_no: str = Form(""), country: str = Form(""), company_age_days: str = Form(""),
                          entity_type: str = Form("person")):
        _, lang = ui_ctx(request)
        if not public.enabled():
            raise HTTPException(404)
        v = {k: x[:300] for k, x in dict(name=name, phone=phone, email=email, address=address, iban=iban, device_id=device_id,
                                          ip=ip, company_no=company_no, country=country[:2], company_age_days=company_age_days,
                                          entity_type=entity_type if entity_type in ("person", "organisation") else "person").items()}
        r = fraud_demo.assess_demo({k: x for k, x in v.items() if x})
        return render(request, "fraud_demo.html", lang, r=r, v=v, presets=fraud_demo.presets(), preset="")

    @app.get("/changes", response_class=HTMLResponse, include_in_schema=False)
    def changes_page(request: Request):
        _, lang = ui_ctx(request)
        if not public.enabled():
            raise HTTPException(404)
        with tx() as s:
            data = public.list_changes(s, public.real_sources())
        return render(request, "changes.html", lang, data=data, max_age=public.PUBLIC_MAX_AGE_HOURS)

    @app.get("/evidence", response_class=HTMLResponse, include_in_schema=False)
    def evidence_page(request: Request):
        _, lang = ui_ctx(request)
        if not public.enabled():
            raise HTTPException(404)
        return render(request, "evidence.html", lang, ev=public.evidence_table())

    @app.get("/try", response_class=HTMLResponse, include_in_schema=False)
    def try_page(request: Request, name: str = "", entity_type: str = "person", dob: str = "", nationality: str = ""):
        _, lang = ui_ctx(request)
        if not public.enabled():
            raise HTTPException(404)
        query = None
        if name:   # example links prefill the form; the user still presses Run
            try:
                b = _Sandbox(name=name, entity_type=entity_type, dob=dob or None,
                             nationality=(nationality or "").upper() or None)
                query = _sandbox_req(b.name, b.entity_type, b.dob, b.nationality)
            except Exception:
                query = None
        return render(request, "try.html", lang, r=None, query=query, sources=public.real_sources())

    @app.post("/try", response_class=HTMLResponse, include_in_schema=False)
    def try_submit(request: Request, name: str = Form(...), entity_type: str = Form("person"),
                   dob: str = Form(""), nationality: str = Form("")):
        _, lang = ui_ctx(request)
        if not public.enabled():
            raise HTTPException(404)
        try:
            b = _Sandbox(name=name, entity_type=entity_type, dob=dob or None, nationality=(nationality or "").upper() or None)
            req = _sandbox_req(b.name, b.entity_type, b.dob, b.nationality)
        except Exception as e:
            return render(request, "try.html", lang, r=None, error=str(e).splitlines()[0], sources=public.real_sources())
        with tx() as s:
            r = public.sandbox_screen(s, req)
        return render(request, "try.html", lang, r=r, query=req, sources=public.real_sources())

    @app.get("/ui/login", response_class=HTMLResponse, include_in_schema=False)
    def login_page(request: Request, error: str = ""):
        _, lang = ui_ctx(request)
        return render(request, "login.html", lang, error=error, demo=os.environ.get("NEXUS_DEMO", "1") == "1",
                      playground=public.PLAYGROUND_KEYS if public.enabled() else None)

    @app.post("/ui/login", include_in_schema=False)
    def login(request: Request, key: str = Form(...)):
        with tx() as s:
            try:
                auth(s, key)
            except HTTPException:
                return RedirectResponse("/ui/login?error=1", status_code=303)
        r = RedirectResponse("/ui", status_code=303)
        https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
        r.set_cookie("nx_key", key, httponly=True, samesite="strict", secure=https, max_age=8 * 3600)
        return r

    @app.get("/ui/logout", include_in_schema=False)
    def logout():
        r = RedirectResponse("/ui/login", status_code=303)
        r.delete_cookie("nx_key")
        return r

    @app.get("/ui/lang/{lang}", include_in_schema=False)
    def set_lang(lang: str, request: Request):
        r = RedirectResponse(request.headers.get("referer", "/ui"), status_code=303)
        r.set_cookie("nx_lang", "sv" if lang == "sv" else "en", samesite="strict")
        return r

    def ui_auth(request):
        key, lang = ui_ctx(request)
        return key, lang

    @app.get("/ui", response_class=HTMLResponse, include_in_schema=False)
    def dashboard(request: Request):
        key, lang = ui_auth(request)
        with tx() as s:
            try:
                ctx = auth(s, key)
            except HTTPException:
                return RedirectResponse("/ui/login", status_code=303)
            pol = TenantPolicy(**ctx.tenant.policy)
            srcs = [sources.view(s, r.authority, r.max_age_hours)[0] for r in pol.required_sources]
            cs = s.scalars(scoped(Case, ctx.tenant.id).order_by(Case.created_at.desc()).limit(50)).all()
            rows = []
            for c in cs:
                scr = s.get(Screening, c.screening_id)
                cust = s.get(Customer, scr.customer_id)
                rows.append({"id": c.id, "kind": c.kind, "status": c.status, "customer": cust.name,
                             "states": [i["state"] for i in c.items], "created": c.created_at})
            recent = s.scalars(scoped(Screening, ctx.tenant.id).order_by(Screening.created_at.desc()).limit(10)).all()
            rec = [{"id": r.id, "outcome": r.outcome, "health": r.job_health, "trigger": r.trigger,
                    "customer": s.get(Customer, r.customer_id).name} for r in recent]
            return render(request, "dashboard.html", lang, ctx=ctx, policy=pol, sources=srcs, cases=rows, recent=rec)

    @app.get("/ui/screen", response_class=HTMLResponse, include_in_schema=False)
    def screen_form(request: Request):
        key, lang = ui_auth(request)
        with tx() as s:
            try:
                ctx = auth(s, key)
            except HTTPException:
                return RedirectResponse("/ui/login", status_code=303)
            return render(request, "screen.html", lang, ctx=ctx)

    @app.post("/ui/screen", include_in_schema=False)
    def screen_submit(request: Request, customer_ref: str = Form(...), name: str = Form(...),
                      entity_type: str = Form("person"), dob: str = Form(""), dob_verified: str = Form(""),
                      nationality: str = Form(""), id_type: str = Form(""), id_issuer: str = Form(""),
                      id_value: str = Form(""), id_verified: str = Form("")):
        key, lang = ui_auth(request)
        with tx() as s:
            ctx = auth(s, key)
            need(ctx, "analyst", "reviewer", "mlro", "admin")
            ids = [{"type": id_type, "issuer": id_issuer.upper(), "value": id_value, "verified": bool(id_verified)}] if id_value else []
            try:
                req = ScreeningRequestIn(customer_ref=customer_ref, name=name, entity_type=entity_type, dob=dob or None,
                                         dob_verified=bool(dob_verified), nationality=(nationality or "").upper() or None,
                                         identifiers=ids)
            except Exception as e:
                return render(request, "screen.html", lang, ctx=ctx, error=str(e).splitlines()[0])
            cust = screening.upsert_customer(s, ctx.tenant, req)
            scr = screening.run(s, ctx.tenant, cust, trigger="onboarding", actor=ctx.user)
            sid = scr.id
        return RedirectResponse(f"/ui/screenings/{sid}", status_code=303)

    @app.get("/ui/screenings/{sid}", response_class=HTMLResponse, include_in_schema=False)
    def screening_page(sid: str, request: Request):
        key, lang = ui_auth(request)
        with tx() as s:
            try:
                ctx = auth(s, key)
            except HTTPException:
                return RedirectResponse("/ui/login", status_code=303)
            scr = s.scalars(scoped(Screening, ctx.tenant.id).where(Screening.id == sid)).first()
            if scr is None:
                raise HTTPException(404)
            return render(request, "screening.html", lang, ctx=ctx, r=screening_view(s, ctx, scr),
                          customer=s.get(Customer, scr.customer_id))

    @app.get("/ui/cases/{cid}", response_class=HTMLResponse, include_in_schema=False)
    def case_page(cid: str, request: Request, error: str = ""):
        key, lang = ui_auth(request)
        with tx() as s:
            try:
                ctx = auth(s, key)
            except HTTPException:
                return RedirectResponse("/ui/login", status_code=303)
            try:
                v = case_view(s, ctx, cases_mod.get_case(s, ctx.tenant.id, cid))
            except cases_mod.CaseError:
                raise HTTPException(404)
            return render(request, "case.html", lang, ctx=ctx, c=v, error=error)

    @app.post("/ui/cases/{cid}/decide", include_in_schema=False)
    def case_decide(cid: str, request: Request, entity_ref: str = Form(...), action: str = Form(...), reason: str = Form("")):
        key, _ = ui_auth(request)
        try:
            with tx() as s:
                ctx = auth(s, key)
                cases_mod.decide(s, ctx.tenant, cid, entity_ref, ctx.user, ctx.role, action, reason)
        except cases_mod.CaseError as e:
            from urllib.parse import quote
            return RedirectResponse(f"/ui/cases/{cid}?error={quote(str(e))}", status_code=303)
        return RedirectResponse(f"/ui/cases/{cid}", status_code=303)

    # ---- mock filing pages
    def _ui_ctx(request):
        key, lang = ui_auth(request)
        return key, lang


    @app.get("/v1/assist/report", tags=["assist governance"])
    def assist_report_api(x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = auth(s, x_api_key)
            need(ctx, "auditor", "reviewer", "mlro", "admin")
            return {"engine": ASSIST_ENGINE, **assist_report.agreement(s, ctx.tenant.id)}

    @app.get("/v1/policy-qa", tags=["assist governance"])
    def policy_qa_api(q: str, x_api_key: str | None = Header(None)):
        with tx() as s:
            auth(s, x_api_key)
        return policy_qa_mod.ask(q)

    @app.get("/ui/assist", response_class=HTMLResponse, include_in_schema=False)
    def assist_page(request: Request, q: str = ""):
        key, lang = _ui_ctx(request)
        with tx() as s:
            try:
                ctx = auth(s, key)
            except HTTPException:
                return RedirectResponse("/ui/login", status_code=303)
            rep = assist_report.agreement(s, ctx.tenant.id) if ctx.role in ("auditor", "reviewer", "mlro", "admin") else None
            from . import assist_attack as _aa
            attack = _aa.cached()
        return render(request, "assist.html", lang, ctx=ctx, rep=rep, engine=ASSIST_ENGINE, attack=attack, q=q,
                      qa=policy_qa_mod.ask(q) if q else None)

    @app.get("/ui/reports", response_class=HTMLResponse, include_in_schema=False)
    def reports_page(request: Request):
        key, lang = _ui_ctx(request)
        with tx() as s:
            try:
                ctx = auth(s, key)
            except HTTPException:
                return RedirectResponse("/ui/login", status_code=303)
            rows = [{"r": r, "clock": reports_mod.clock(r)} for r in reports_mod.list_reports(s, ctx.tenant)]
            return render(request, "reports.html", lang, ctx=ctx, rows=rows)

    @app.get("/ui/reports/{rid}", response_class=HTMLResponse, include_in_schema=False)
    def report_page(rid: str, request: Request, error: str = ""):
        key, lang = _ui_ctx(request)
        with tx() as s:
            try:
                ctx = auth(s, key)
            except HTTPException:
                return RedirectResponse("/ui/login", status_code=303)
            try:
                v = reports_mod.view(reports_mod.get_report(s, ctx.tenant.id, rid))
            except reports_mod.ReportError:
                raise HTTPException(404)
            return render(request, "report.html", lang, ctx=ctx, v=v, error=error, destinations=reports_mod.DESTINATIONS)

    def _ui_report_action(request, fn, to_new: bool = False, back: str | None = None):
        from urllib.parse import quote
        key, _ = ui_auth(request)
        dest = back
        try:
            with tx() as s:
                ctx = auth(s, key)
                r = fn(s, ctx)
                dest = f"/ui/reports/{r.id}" if (to_new or back is None) else back
        except reports_mod.ReportError as e:
            return RedirectResponse(f"{back}?error={quote(str(e))}", status_code=303)
        return RedirectResponse(dest, status_code=303)

    @app.post("/ui/cases/{cid}/report", include_in_schema=False)
    def ui_draft_report(cid: str, request: Request, destination: str = Form("FIU-SE-FILE-MOCK")):
        return _ui_report_action(request, lambda s, c: reports_mod.draft(s, c.tenant, cid, c.user, c.role, destination),
                                 to_new=True, back=f"/ui/cases/{cid}")

    @app.post("/ui/reports/{rid}/edit", include_in_schema=False)
    def ui_edit_report(rid: str, request: Request, narrative: str = Form(""), grounds: str = Form(""), destination: str = Form("")):
        return _ui_report_action(request, lambda s, c: reports_mod.edit(s, c.tenant, rid, c.user, c.role, narrative, destination or None, grounds),
                                 back=f"/ui/reports/{rid}")

    @app.post("/ui/reports/{rid}/approve", include_in_schema=False)
    def ui_approve_report(rid: str, request: Request):
        return _ui_report_action(request, lambda s, c: reports_mod.approve(s, c.tenant, rid, c.user, c.role), back=f"/ui/reports/{rid}")

    @app.post("/ui/reports/{rid}/submit", include_in_schema=False)
    def ui_submit_report(rid: str, request: Request):
        return _ui_report_action(request, lambda s, c: reports_mod.submit_mock(s, c.tenant, rid, c.user, c.role), back=f"/ui/reports/{rid}")

    @app.post("/ui/reports/{rid}/refile", include_in_schema=False)
    def ui_refile_report(rid: str, request: Request):
        return _ui_report_action(request, lambda s, c: reports_mod.refile(s, c.tenant, rid, c.user, c.role), to_new=True, back=f"/ui/reports/{rid}")

    @app.get("/ui/audit", response_class=HTMLResponse, include_in_schema=False)
    def audit_page(request: Request):
        key, lang = ui_auth(request)
        with tx() as s:
            try:
                ctx = auth(s, key)
            except HTTPException:
                return RedirectResponse("/ui/login", status_code=303)
            if ctx.role not in ("auditor", "mlro", "admin"):
                raise HTTPException(403, "auditor, MLRO or admin only")
            ok, msg = audit.verify(s, ctx.tenant.id)
            rows = s.scalars(select(AuditEvent).where(AuditEvent.tenant_id == ctx.tenant.id)
                             .order_by(AuditEvent.id.desc()).limit(200)).all()
            return render(request, "audit.html", lang, ctx=ctx, ok=ok, msg=msg, rows=rows)

    return app

