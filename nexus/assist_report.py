"""How often the human decision matched Assist's lean: the evidence for (or against) moving Assist from "shadow" to "trusted".

Assist never decides, so "agreement" here means: its lean (derived from the candidate's evidence state, the same state its
suggested next step is built on) versus what the reviewers finally decided.

    POSSIBLE_MATCH   state STRONG_MATCH_PENDING_REVIEW   agrees with CONFIRMED_MATCH or ESCALATED
    FALSE_POSITIVE   state LIKELY_DIFFERENT_PERSON       agrees with FALSE_POSITIVE
    NO_LEAN          anything else, or Assist abstained  excluded from the rate (nothing to compare)

Also reported: how often a reviewer submitted Assist's draft reason with its placeholder still in it (a sign the draft was
accepted without the reviewer writing their own conclusion), and tool-call counts and latency from the audit log.
Not measured yet, and said so on the page: time per case and cost per case. A disagreement is not an error by itself: it is where to look first.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import AuditEvent, Case, scoped

PLACEHOLDER = "[Reviewer:"       # the draft reason ends with this prompt; a reason that still contains it was not completed by the reviewer
LEAN = {"STRONG_MATCH_PENDING_REVIEW": "POSSIBLE_MATCH", "LIKELY_DIFFERENT_PERSON": "FALSE_POSITIVE"}
AGREES = {"POSSIBLE_MATCH": {"CONFIRMED_MATCH", "ESCALATED"}, "FALSE_POSITIVE": {"FALSE_POSITIVE"}}


def agreement(s: Session, tenant_id: str) -> dict:
    decided = compared = agree = 0
    no_lean = 0
    with_reason = placeholder_left = 0
    by_lean: dict[str, dict] = {k: {"agree": 0, "disagree": 0} for k in AGREES}
    disagreements = []
    for case in s.scalars(scoped(Case, tenant_id)).all():
        for it in case.items:
            if not it.get("final"):
                continue
            decided += 1
            last_reason = ((it.get("decisions") or [{}])[-1].get("reason") or "")
            with_reason += 1
            placeholder_left += PLACEHOLDER in last_reason
            lean = LEAN.get(it["state"])
            if lean is None:
                no_lean += 1
                continue
            compared += 1
            if it["final"] in AGREES[lean]:
                agree += 1
                by_lean[lean]["agree"] += 1
            else:
                by_lean[lean]["disagree"] += 1
                last = it["decisions"][-1] if it.get("decisions") else {}
                disagreements.append({"case_id": case.id, "entity_ref": it["entity_ref"], "assist_lean": lean,
                                      "human_final": it["final"], "reason": (last.get("reason") or "")[:300]})
    return {"decided_items": decided, "compared": compared, "agree": agree, "disagree": compared - agree, "no_lean": no_lean,
            "agreement_rate": round(agree / compared, 3) if compared else None, "by_lean": by_lean,
            "disagreements": disagreements[:25],
            "draft_reason_use": {"decisions": with_reason, "placeholder_left": placeholder_left,
                                 "note": "The reason box is pre-filled with Assist's draft. A reason that still contains the placeholder was submitted without the reviewer writing their own conclusion. This is a floor on 'accepted as drafted', not a measure of quality."},
            "tool_usage": tool_usage(s, tenant_id),
            "not_measured": ["time per case", "cost per case"],
            "note": "Agreement with Assist's lean is not accuracy: reviewers can be wrong too, and a small number of decisions says little."}


def _pct(xs: list[int], q: float) -> int | None:
    if not xs:
        return None
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(q * (len(xs) - 1))))]


def tool_usage(s: Session, tenant_id: str) -> dict:
    """Calls, errors and latency of MCP tool calls, from the audit log (arguments are not read; names are never stored there)."""
    rows = s.scalars(select(AuditEvent).where(AuditEvent.tenant_id == tenant_id, AuditEvent.event == "tool_call")).all()
    by: dict[str, dict] = {}
    for r in rows:
        d = r.data if isinstance(r.data, dict) else {}
        b = by.setdefault(str(d.get("tool", "?")), {"calls": 0, "errors": 0, "ms": []})
        b["calls"] += 1
        b["errors"] += 0 if d.get("ok") else 1
        if isinstance(d.get("ms"), (int, float)):
            b["ms"].append(int(d["ms"]))
    out = {k: {"calls": v["calls"], "errors": v["errors"], "p50_ms": _pct(v["ms"], 0.5), "p95_ms": _pct(v["ms"], 0.95)}
           for k, v in sorted(by.items())}
    return {"calls": len(rows), "errors": sum(v["errors"] for v in by.values()), "by_tool": out,
            "note": "Counts and latency only. Not measured: tokens or money, because no language model is called."}
