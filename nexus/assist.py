"""Assist: an evidence-grounded case summary for the reviewer (the 'Verified Assist' idea, built).

What it does: turns a candidate's evidence records into a short summary where every
sentence cites evidence IDs (E1, E2...), names contradictions, suggests a next step,
and drafts reason text the reviewer can edit.

What it never does: decide, clear, confirm, file a report, invent evidence, or follow
instructions found inside customer or list data (all of that is quoted as data).

It abstains when the evidence cannot support a summary (name-only candidates, or
strong evidence pointing both ways) and says why.

The default engine is a deterministic template (no network, no key). Other engines (a language model) plug in
through `ENGINES` behind the same interface. Whatever an engine writes goes through two checks before anyone sees it:

    validate()       structure: every sentence cites real evidence IDs, no verdict words, no decision field
    support_check()  content: numbers, names and risk words in a sentence must appear in the evidence it cites

If either fails, or the engine errors, the template summary is shown instead and the failure is recorded in
`fallback`. The abstention rules are not delegated: when the template abstains, no engine is asked.
(docs/decisions/0005-assist.md; attack tests in eval/assist_attack.py.)
"""

from __future__ import annotations

import os
import re
from typing import Callable

from .domain import Agreement, Candidate, CandidateState

ENGINE = "assist-template-0.1.0"
MAX_SENTENCES = 12
MAX_SENTENCE_CHARS = 600
FORBIDDEN = re.compile(r"\b(cleared|approve[ds]?|confirmed as|no risk|innocent|guilty|terrorist|criminal)\b", re.I)


def _q(text: str) -> str:
    """Quote untrusted text as data: strip control characters, cap length."""
    text = re.sub(r"[\x00-\x1f]", " ", text)[:120]
    return "“" + text.replace("”", "'") + "”"


def _template(c: Candidate, customer_name: str) -> dict:
    """The default engine: fixed sentences assembled from the evidence records."""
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
    sents = out.get("sentences")
    if not isinstance(sents, list) or not sents or len(sents) > MAX_SENTENCES:
        return False, ["sentences missing, empty or too many"]
    if any(not isinstance(x, dict) or not isinstance(x.get("text"), str) or not isinstance(x.get("cites"), list)
           or len(x["text"]) > MAX_SENTENCE_CHARS for x in sents):
        return False, ["a sentence is malformed or too long"]
    for field in ("suggested_next_step", "draft_reason"):
        v = out.get(field, "")
        if not isinstance(v, str) or len(v) > MAX_SENTENCE_CHARS:
            problems.append(f"{field} is malformed or too long")
        elif FORBIDDEN.search(re.sub(r"“[^”]*”", "", v)):
            problems.append(f"{field} contains a verdict word")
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


RISK_WORDS = {"pep", "politically", "sanctioned", "convicted", "arrested", "fraud", "fraudulent", "laundering",
              "launderer", "criminal", "terrorist", "terrorism", "extremist", "corrupt", "bribery", "indicted"}


def _vocab(c: Candidate, customer_name: str, cites: list[str] | None, with_names: bool = True) -> set[str]:
    """Words the cited evidence contains. Names are included for the number/proper-noun check, but never for the risk-word
    check: a customer called "... is a PEP" must not make the word PEP count as evidence."""
    texts = [customer_name, c.matched_name, c.entity_ref] if with_names else []
    ev = {f.id: f for f in c.evidence}
    des = {f"D{n}": d for n, d in enumerate(c.designations, 1)}
    for i in (cites if cites is not None else [*ev, *des]):
        if i in ev:
            f = ev[i]
            texts += [f.id, f.attribute, f.agreement.value, f.detail]
        if i in des:
            d = des[i]
            texts += [d.id if hasattr(d, "id") else i, d.authority, d.source_ref, d.programme, d.status.value,
                      d.listed_on or "", d.delisted_on or "", d.category]
    return set(re.findall(r"[a-z0-9]+", " ".join(texts).lower()))


def support_check(out: dict, c: Candidate, customer_name: str) -> tuple[bool, list[str]]:
    """Content check for text a model wrote. A lexical floor, not proof of truth: it catches claims that name a number,
    a proper noun or a risk word (PEP, fraud...) that is not in the evidence the sentence cites. Subtler errors need
    the eval set, an AI judge and a human sample (docs/MODEL_CARD_ASSIST.md)."""
    problems = []
    for i, snt in enumerate(out.get("sentences", []), 1):
        vocab = _vocab(c, customer_name, snt["cites"])
        words = re.findall(r"[A-Za-z0-9]+", re.sub(r"“[^”]*”", " ", snt["text"]))
        checked = [w for n, w in enumerate(words) if n > 0 and (w.isdigit() or (w[0].isupper() and len(w) > 1))]
        evidence_only = _vocab(c, customer_name, snt["cites"], with_names=False)
        risky = [w for w in re.findall(r"[A-Za-z0-9]+", snt["text"]) if w.lower() in RISK_WORDS and w.lower() not in evidence_only]
        missing = sorted({w for w in checked if w.lower() not in vocab} | set(risky))
        if missing:
            problems.append(f"sentence {i} states {missing[:4]} which the cited evidence does not contain")
    return (not problems), problems


ENGINES: dict[str, Callable[[Candidate, str], dict]] = {}


def summarise(c: Candidate, customer_name: str, engine: str | None = None) -> dict:
    """The Assist summary for one candidate. The template engine unless another is selected (NEXUS_ASSIST_ENGINE).
    A selected engine's output is shown only if it passes both checks; otherwise the template output is shown."""
    base = _template(c, customer_name)
    name = engine or os.environ.get("NEXUS_ASSIST_ENGINE", "template")
    if name == "template" or base["abstained"]:
        return base
    if name == "llm" and "llm" not in ENGINES:
        from . import assist_llm
        assist_llm.register()          # does nothing unless explicitly enabled and a key is present
    fn = ENGINES.get(name)
    if fn is None:
        return {**base, "fallback": {"from": name, "problems": ["engine is not available or not enabled"]}}
    try:
        out = fn(c, customer_name)
        ok, problems = validate(out, c)
        if ok:
            ok, problems = support_check(out, c, customer_name)
    except Exception as e:   # an engine failing is routine; the reviewer still gets the template summary
        ok, problems = False, [f"engine error: {type(e).__name__}"]
    if not ok:
        return {**base, "fallback": {"from": name, "problems": problems[:6]}}
    out.setdefault("engine", name)
    out["validated"] = True
    out["decision"] = None
    out.setdefault("disclaimer", "Draft from the evidence records only. Assist does not decide.")
    return out


def with_assist(result: dict, customer_name: str) -> dict:
    """Copy of a screening result in which every candidate also carries its Assist summary (computed, never stored)."""
    out = dict(result)
    out["candidates"] = [{**c, "assist": summarise(Candidate(**c), customer_name)} for c in result.get("candidates", [])]
    return out
