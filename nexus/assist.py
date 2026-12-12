"""Assist: an evidence-grounded case summary for the reviewer (the 'Verified Assist' idea, built).

What it does: turns a candidate's evidence records into a short summary where every
sentence cites evidence IDs (E1, E2...), names contradictions, suggests a next step,
and drafts reason text the reviewer can edit.

What it never does: decide, clear, confirm, file a report, invent evidence, or follow
instructions found inside customer or list data (all of that is quoted as data).

It abstains when the evidence cannot support a summary (name-only candidates, or
strong evidence pointing both ways) and says why.

The default engine is a deterministic template (no network, no key). An LLM back end can
be added behind the same interface; it must pass `validate()` and the grounding tests.
"""

from __future__ import annotations

import re

from .domain import Agreement, Candidate, CandidateState

ENGINE = "assist-template-0.1.0"
FORBIDDEN = re.compile(r"\b(cleared|approve[ds]?|confirmed as|no risk|innocent|guilty|terrorist|criminal)\b", re.I)


def _q(text: str) -> str:
    """Quote untrusted text as data: strip control characters, cap length."""
    text = re.sub(r"[\x00-\x1f]", " ", text)[:120]
    return "“" + text.replace("”", "'") + "”"


def summarise(c: Candidate, customer_name: str) -> dict:
    ev = {f.id: f for f in c.evidence}
    agree = [f for f in c.evidence[1:] if f.agreement in (Agreement.AGREE, Agreement.PARTIAL)]
    contra = [f for f in c.evidence[1:] if f.agreement == Agreement.CONTRADICT]
    unknown = [f for f in c.evidence[1:] if f.agreement in (Agreement.UNKNOWN, Agreement.NOT_COMPARABLE)]
    strong_agree = [f for f in agree if f.points >= 3]
    strong_contra = [f for f in contra if f.points <= -3]

    if c.state == CandidateState.INSUFFICIENT_INFORMATION:
        return _abstain(c, "Only the name could be compared. Collect date of birth, nationality or an identifier "
                           "before anyone decides.", ["E1"])
    if strong_agree and strong_contra:
        return _abstain(c, "Strong evidence points both ways ("
                           + ", ".join(f.id for f in strong_agree + strong_contra)
                           + "). This needs a person to check the source documents.",
                        [f.id for f in strong_agree + strong_contra])

    sents = [{"text": f"The customer {_q(customer_name)} was compared with the listed name {_q(c.matched_name)}: "
                      f"{ev['E1'].detail}.", "cites": ["E1"]}]
    if agree:
        sents.append({"text": "Supporting evidence: " + "; ".join(f.detail for f in agree) + ".",
                      "cites": [f.id for f in agree]})
    if contra:
        sents.append({"text": "Contradicting evidence: " + "; ".join(f.detail for f in contra) + ".",
                      "cites": [f.id for f in contra]})
    if unknown:
        sents.append({"text": "Not comparable or missing: " + "; ".join(f.attribute for f in unknown) + ".",
                      "cites": [f.id for f in unknown]})
    did = {id(d): f"D{n}" for n, d in enumerate(c.designations, 1)}
    act = [d for d in c.designations if d.applicable]
    inactive = [d for d in c.designations if not d.applicable]
    if act:
        sents.append({"text": "Designations in force in this policy scope: "
                              + "; ".join(f"{d.authority} {d.programme} ({d.status.value})" for d in act) + ".",
                      "cites": [did[id(d)] for d in act]})
    if inactive:
        sents.append({"text": "Not in force or out of scope: "
                              + "; ".join(f"{d.authority} {d.status.value}" for d in inactive) + ".",
                      "cites": [did[id(d)] for d in inactive]})

    if c.state == CandidateState.STRONG_MATCH_PENDING_REVIEW:
        step = ("Check the matching attributes against the source record, then decide; "
                "a second reviewer must agree before this closes.")
    elif c.state == CandidateState.LIKELY_DIFFERENT_PERSON:
        step = ("Confirm the contradicting attribute from a verified document; if it holds, "
                "the reviewer may record a false positive citing " + ", ".join(f.id for f in strong_contra or contra) + ".")
    else:
        step = "Request the missing attributes (" + (", ".join(f.attribute for f in unknown) or "documents") + ") before deciding."
    draft = ("Reviewed candidate " + c.entity_ref + ". Relied on " + ", ".join(f.id for f in agree + contra)
             + ". [Reviewer: state your conclusion and the document you checked.]")
    out = {"engine": ENGINE, "abstained": False, "sentences": sents, "suggested_next_step": step,
           "draft_reason": draft, "decision": None,
           "disclaimer": "Draft from the evidence records only. Assist does not decide."}
    ok, problems = validate(out, c)
    if not ok:
        return _abstain(c, "Summary failed its own grounding check: " + "; ".join(problems), [])
    return out


def _abstain(c: Candidate, why: str, cites: list[str]) -> dict:
    return {"engine": ENGINE, "abstained": True, "sentences": [{"text": why, "cites": cites}],
            "suggested_next_step": why, "draft_reason": "", "decision": None,
            "disclaimer": "Assist abstained. A person must review the evidence directly."}


def validate(out: dict, c: Candidate) -> tuple[bool, list[str]]:
    """Grounding check: every sentence cites at least one existing evidence ID; no verdict words
    outside quoted data; no decision field."""
    ids = {f.id for f in c.evidence} | {f"D{n}" for n in range(1, len(c.designations) + 1)}
    problems = []
    for i, snt in enumerate(out["sentences"], 1):
        if not snt["cites"]:
            problems.append(f"sentence {i} cites nothing")
        if any(x not in ids for x in snt["cites"]):
            problems.append(f"sentence {i} cites unknown evidence")
        unquoted = re.sub(r"“[^”]*”", "", snt["text"])
        if FORBIDDEN.search(unquoted):
            problems.append(f"sentence {i} contains a verdict word")
    if out.get("decision") is not None:
        problems.append("Assist must not return a decision")
    return (not problems), problems


def with_assist(result: dict, customer_name: str) -> dict:
    """Copy of a screening result in which every candidate also carries its Assist summary (computed, never stored)."""
    out = dict(result)
    out["candidates"] = [{**c, "assist": summarise(Candidate(**c), customer_name)} for c in result.get("candidates", [])]
    return out
