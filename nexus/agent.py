"""A bounded, read-only investigator: the smallest honest example of an AI agent loop.

What makes it an agent loop: it plans a step, calls a tool, reads the result, and decides the next step.
What makes it safe enough to show a CPO:

* Tool allow-list: three read-only tools. It cannot decide, close, file or change anything (WRITE_TOOLS is empty).
* Step cap: it stops after `max_steps` calls and says so, however the case looks. No loops, no runaway cost.
* Trace: every step records the tool, the arguments, whether it worked, and what it saw. The trace is the audit record.
* Fails closed: a tool error ends the run with the error shown; it does not guess.
* Proposal, not decision: the output is notes for the reviewer. `decision` is always None.
* Tool results are data: text read from a case is never treated as an instruction.

The planner here is a fixed rule list, so the run is repeatable and testable. A language model can replace the planner
behind the same allow-list, cap and trace; that swap is the point of the design, and the eval below is what it would have to pass
(task completion, right tool for the step, steps used, no forbidden call).
"""

from __future__ import annotations

import time

from sqlalchemy.orm import Session

from . import mcp_tools
from .mcp_tools import Ctx, ToolError

ALLOWED = ("get_case", "get_evidence", "ask_policy")
MAX_STEPS_HARD = 10


def investigate(s: Session, ctx: Ctx, case_id: str, max_steps: int = 6) -> dict:
    cap = max(1, min(int(max_steps), MAX_STEPS_HARD))
    trace: list[dict] = []
    state = {"stopped": None}

    def step(tool: str, args: dict, why: str):
        if len(trace) >= cap:
            state["stopped"] = "step_cap"
            return None
        t0 = time.monotonic()
        rec = {"n": len(trace) + 1, "why": why, "tool": tool, "args": args, "ok": False}
        trace.append(rec)
        if tool not in ALLOWED:
            rec["error"] = "refused: tool is not on the investigator's allow-list"
            state["stopped"] = "refused_tool"
            return None
        try:
            out = mcp_tools.run_tool(s, ctx, tool, args, via="agent")
            rec["ok"] = True
            return out
        except ToolError as e:
            rec["error"] = str(e)
            state["stopped"] = "tool_error"
            return None
        finally:
            rec["ms"] = round((time.monotonic() - t0) * 1000)

    case = step("get_case", {"case_id": case_id}, "Read the case before anything else.")
    notes, items_out = [], []
    if case:
        trace[-1]["saw"] = f"status {case['status']}, {len(case['items'])} candidate(s)"
        open_items = [i for i in case["items"] if not i["final"]]
        notes.append(f"Case is {case['status']}; {len(open_items)} of {len(case['items'])} candidate(s) still open.")
        asked_dual = asked_dob = False
        for it in open_items:
            ev = step("get_evidence", {"case_id": case_id, "entity_ref": it["entity_ref"]}, f"Read the evidence for {it['entity_ref']}.")
            if state["stopped"]:
                break
            agree = [f for f in ev["evidence"][1:] if f["agreement"] in ("AGREE", "PARTIAL")]
            contra = [f for f in ev["evidence"][1:] if f["agreement"] == "CONTRADICT"]
            unknown = [f["attribute"] for f in ev["evidence"][1:] if f["agreement"] in ("UNKNOWN", "NOT_COMPARABLE")]
            trace[-1]["saw"] = f"{len(agree)} agree, {len(contra)} contradict, {len(unknown)} not comparable"
            if it["dual_control"] and not asked_dual:
                asked_dual = True
                p = step("ask_policy", {"question": "Who has to agree before a strong match can be closed?"}, "Strong match: check the review rule.")
                if p:
                    trace[-1]["saw"] = (p["passages"][0]["source"] if p["answered"] else "no answer in the notes")
                if state["stopped"]:
                    break
            if any(f["attribute"] == "dob" for f in contra) and not asked_dob:
                asked_dob = True
                p = step("ask_policy", {"question": "What is DOB_MISMATCH worth in points?"}, "Date of birth contradicts: check how much that weighs.")
                if p:
                    trace[-1]["saw"] = (p["passages"][0]["source"] if p["answered"] else "no answer in the notes")
                if state["stopped"]:
                    break
            lean = ("needs a person to check the source documents (evidence points both ways)" if agree and contra and any(f["points"] >= 3 for f in ev["evidence"][1:] if f["agreement"] == "AGREE") and any(f["points"] <= -3 for f in ev["evidence"][1:] if f["agreement"] == "CONTRADICT")
                    else "evidence supports a possible match: check the attributes against the source, then a person decides" if it["state"] == "STRONG_MATCH_PENDING_REVIEW"
                    else "evidence leans to a different person: confirm the contradicting attribute from a verified document" if it["state"] == "LIKELY_DIFFERENT_PERSON"
                    else "not enough to say: collect the missing attributes first")
            items_out.append({"entity_ref": it["entity_ref"], "state": it["state"], "lean": lean, "missing": unknown,
                              "cited_evidence": [f["id"] for f in agree + contra]})
    stopped = state["stopped"] or ("completed" if case else "tool_error")
    return {"case_id": case_id, "stopped_because": stopped, "steps": len(trace), "step_cap": cap, "completed": stopped == "completed",
            "tools_used": sorted({t["tool"] for t in trace if t["ok"]}), "trace": trace, "notes": notes,
            "proposal": {"items": items_out, "decision": None,
                         "requires": "A reviewer decides each item; a second, different reviewer approves a strong match."},
            "disclaimer": "Read-only notes for the reviewer. The investigator does not decide, close, file or change anything."}
