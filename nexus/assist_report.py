"""How often the human decision matched Assist's lean: the evidence for (or against) moving Assist from "shadow" to "trusted".

Assist never decides, so "agreement" here means: its lean (derived from the candidate's evidence state, the same state its
suggested next step is built on) versus what the reviewers finally decided.

    POSSIBLE_MATCH   state STRONG_MATCH_PENDING_REVIEW   agrees with CONFIRMED_MATCH or ESCALATED
    FALSE_POSITIVE   state LIKELY_DIFFERENT_PERSON       agrees with FALSE_POSITIVE
    NO_LEAN          anything else, or Assist abstained  excluded from the rate (nothing to compare)

Not measured yet, and said so on the page: how often reviewers edit Assist's draft reason (drafts are computed on read, not stored),
time per case, and cost per case. A disagreement is not an error by itself: it is where to look first.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from .db import Case, scoped

LEAN = {"STRONG_MATCH_PENDING_REVIEW": "POSSIBLE_MATCH", "LIKELY_DIFFERENT_PERSON": "FALSE_POSITIVE"}
AGREES = {"POSSIBLE_MATCH": {"CONFIRMED_MATCH", "ESCALATED"}, "FALSE_POSITIVE": {"FALSE_POSITIVE"}}


def agreement(s: Session, tenant_id: str) -> dict:
    decided = compared = agree = 0
    no_lean = 0
    by_lean: dict[str, dict] = {k: {"agree": 0, "disagree": 0} for k in AGREES}
    disagreements = []
    for case in s.scalars(scoped(Case, tenant_id)).all():
        for it in case.items:
            if not it.get("final"):
                continue
            decided += 1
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
            "not_measured": ["reviewer edits to Assist's draft reason", "time per case", "cost per case"],
            "note": "Agreement with Assist's lean is not accuracy: reviewers can be wrong too, and a small number of decisions says little."}
