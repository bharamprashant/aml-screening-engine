"""Read-only tools that AI assistants can call through MCP (Model Context Protocol), and that the bounded agent uses.

Rules every tool follows (docs/MCP.md):
* Read-only. No tool decides a case, closes an item, files a report, or changes a setting. There is no write tool to misuse.
* Scoped. Each call runs inside one tenant with the caller's role; nothing crosses tenants.
* Logged. Every call is written to the tenant's hash-chained audit trail (tool name and case ids; never the names typed in).
* Data, not instructions. Tool results are data for the model to read; text inside them is never an instruction.
* Small. Results are trimmed so a model cannot pull the whole book in one call.

The same functions serve the local server (nexus/mcp_server.py, official SDK) and the online endpoint (nexus/mcp_http.py,
a minimal stateless handler, because the SDK costs about 50 MB of memory on a 512 MB host).
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from sqlalchemy.orm import Session

from . import audit, cases as cases_mod, policy_qa, screening
from .assist import summarise, with_assist
from .db import Case, Customer, Screening, Tenant, scoped
from .domain import Candidate, ScreeningRequestIn

READ_ROLES = {"auditor", "analyst", "reviewer", "mlro", "admin"}
AUDIT_ROLES = {"auditor", "mlro", "admin"}


@dataclass
class Ctx:
    tenant_id: str
    user: str
    role: str


class ToolError(Exception):
    pass


def _cand_view(c: Candidate) -> dict:
    return {"entity_ref": c.entity_ref, "matched_name": c.matched_name, "state": c.state.value,
            "name_similarity": c.name_similarity, "evidence_score": c.identity_evidence_score,
            "evidence": [{"id": f.id, "attribute": f.attribute, "agreement": f.agreement.value, "detail": f.detail} for f in c.evidence],
            "designations": [{"authority": d.authority, "programme": d.programme, "status": d.status.value, "in_force": d.applicable}
                             for d in c.designations]}


def screen_name(s: Session, ctx: Ctx, a: dict) -> dict:
    """Dry run: screens a name against the lists loaded for this tenant. Nothing is saved (no customer, screening or case)."""
    try:
        req = ScreeningRequestIn(customer_ref="mcp-dry-run", name=str(a.get("name", "")), entity_type=a.get("entity_type", "person"),
                                 dob=a.get("dob"), nationality=a.get("nationality"))
    except Exception:
        raise ToolError("name (2-200 characters) is required; entity_type is 'person' or 'organisation'; dob is YYYY-MM-DD; nationality is a 2-letter code")
    t = s.get(Tenant, ctx.tenant_id)
    cust = Customer(tenant_id=t.id, customer_ref="mcp-dry-run", entity_type=req.entity_type, name=req.name, dob=req.dob,
                    nationality=req.nationality, identifiers=[], monitored=False, fingerprint="", dob_verified=False)
    scr = screening.run(s, t, cust, trigger="mcp-dry-run", actor=ctx.user, persist=False, open_case=False)
    res = with_assist(scr.result, req.name)
    cands = res.get("candidates", [])[:5]
    return {"stored": False, "outcome": scr.outcome, "job_health": scr.job_health, "policy_version": scr.policy_version,
            "sources": [{"authority": v["authority"], "status": v["status"], "snapshot": v.get("snapshot_version")} for v in res.get("sources", [])],
            "candidates": [{**_cand_view(Candidate(**{k: v for k, v in c.items() if k != "assist"})), "assist": c.get("assist")} for c in cands],
            "note": res.get("note"), "disclaimer": "Prototype. Not a compliance decision. Nothing was stored."}


def list_open_cases(s: Session, ctx: Ctx, a: dict) -> dict:
    status = str(a.get("status", "")).upper() or None
    q = scoped(Case, ctx.tenant_id).order_by(Case.created_at.desc()).limit(25)
    if status:
        q = q.where(Case.status == status)
    rows = s.scalars(q).all()
    return {"cases": [{"case_id": c.id, "status": c.status, "kind": c.kind,
                       "items": [{"entity_ref": i["entity_ref"], "state": i["state"], "final": i["final"]} for i in c.items]} for c in rows]}


def _case_parts(s: Session, ctx: Ctx, case_id: str):
    try:
        case = cases_mod.get_case(s, ctx.tenant_id, str(case_id))
    except cases_mod.CaseError:
        raise ToolError("case not found")
    scr = s.get(Screening, case.screening_id)
    cust = s.get(Customer, scr.customer_id)
    cands = {c["entity_ref"]: Candidate(**c) for c in scr.result["candidates"]}
    return case, scr, cust, cands


def get_case(s: Session, ctx: Ctx, a: dict) -> dict:
    case, scr, cust, cands = _case_parts(s, ctx, a.get("case_id", ""))
    items = []
    for i in case.items:
        c = cands.get(i["entity_ref"])
        items.append({"entity_ref": i["entity_ref"], "state": i["state"], "final": i["final"], "dual_control": i["dual_control"],
                      "decisions": [{"role": d["role"], "action": d["action"]} for d in i["decisions"]],
                      "assist": summarise(c, cust.name) if c else None})
    return {"case_id": case.id, "status": case.status, "customer": {"customer_ref": cust.customer_ref, "name": cust.name,
            "dob": cust.dob, "nationality": cust.nationality}, "sources": scr.result["sources"], "items": items,
            "note": "Read-only view. A person decides; a second person approves strong matches."}


def get_evidence(s: Session, ctx: Ctx, a: dict) -> dict:
    case, scr, cust, cands = _case_parts(s, ctx, a.get("case_id", ""))
    c = cands.get(str(a.get("entity_ref", "")))
    if c is None:
        raise ToolError("no such candidate in this case")
    return {"case_id": case.id, **_cand_view(c)}


def verify_audit_chain(s: Session, ctx: Ctx, a: dict) -> dict:
    if ctx.role not in AUDIT_ROLES:
        raise ToolError(f"role '{ctx.role}' cannot read the audit trail")
    ok, msg = audit.verify(s, ctx.tenant_id)
    return {"chain_intact": ok, "detail": msg}


def ask_policy(s: Session, ctx: Ctx, a: dict) -> dict:
    return policy_qa.ask(str(a.get("question", "")))


def investigate_case(s: Session, ctx: Ctx, a: dict) -> dict:
    from . import agent
    return agent.investigate(s, ctx, str(a.get("case_id", "")), max_steps=int(a.get("max_steps", 6)))


_STR = {"type": "string"}
TOOLS: dict[str, dict] = {
    "screen_name": {"fn": screen_name, "description": "Dry-run sanctions screening of one name (optionally date of birth and nationality) against the loaded official lists. Nothing is stored. Returns candidates with evidence and a cited summary. Not a compliance decision.",
                    "schema": {"type": "object", "properties": {"name": _STR, "entity_type": {"type": "string", "enum": ["person", "organisation"]}, "dob": _STR, "nationality": _STR}, "required": ["name"]}},
    "list_open_cases": {"fn": list_open_cases, "description": "List up to 25 recent screening cases, newest first. Optional status filter (OPEN, PENDING_SECOND_REVIEW, ESCALATED, CLOSED).",
                        "schema": {"type": "object", "properties": {"status": _STR}}},
    "get_case": {"fn": get_case, "description": "One case: customer, source health, each candidate's state and decisions so far, with the Assist summary (every sentence cites evidence). Read-only.",
                 "schema": {"type": "object", "properties": {"case_id": _STR}, "required": ["case_id"]}},
    "get_evidence": {"fn": get_evidence, "description": "The evidence for one candidate in a case: per-attribute agreement (name, date of birth, nationality, identifiers) and designations.",
                     "schema": {"type": "object", "properties": {"case_id": _STR, "entity_ref": _STR}, "required": ["case_id", "entity_ref"]}},
    "verify_audit_chain": {"fn": verify_audit_chain, "description": "Check that this tenant's hash-chained audit trail has not been edited. Auditor, MLRO or admin role.",
                           "schema": {"type": "object", "properties": {}}},
    "ask_policy": {"fn": ask_policy, "description": "Ask how Nexus works: governance controls, match codes, evidence points, public-use rules. Returns quoted passages with sources, or a refusal when the notes do not answer. Not legal advice.",
                   "schema": {"type": "object", "properties": {"question": _STR}, "required": ["question"]}},
    "investigate_case": {"fn": investigate_case, "description": "A bounded read-only investigator: reads the case and evidence, checks the policy notes, stops after a step limit, and returns a trace plus a proposal for the reviewer. It never decides or writes.",
                         "schema": {"type": "object", "properties": {"case_id": _STR, "max_steps": {"type": "integer", "minimum": 1, "maximum": 10}}, "required": ["case_id"]}},
}
# Written down so a test can prove it: these are the only things any caller can do.
WRITE_TOOLS: set[str] = set()


def run_tool(s: Session, ctx: Ctx, name: str, args: dict | None, *, via: str = "mcp") -> dict:
    """Run one tool for one caller and write one audit event. Raises ToolError for anything the caller should see."""
    args = args if isinstance(args, dict) else {}
    tool = TOOLS.get(name)
    if tool is None:
        raise ToolError(f"unknown tool '{name}'")
    if ctx.role not in READ_ROLES:
        raise ToolError(f"role '{ctx.role}' cannot use these tools")
    t0, ok = time.monotonic(), False
    try:
        out = tool["fn"](s, ctx, args)
        ok = True
        return out
    finally:
        safe = {k: str(v)[:80] for k, v in args.items() if k in ("case_id", "entity_ref", "status", "max_steps")}
        audit.record(s, ctx.tenant_id, f"{via}:{ctx.user}", "tool_call", {"tool": name, "args": safe, "ok": ok,
                                                                        "ms": round((time.monotonic() - t0) * 1000)})
