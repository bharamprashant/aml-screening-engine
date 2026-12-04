"""Screening workflow: screen -> route to a human -> decide -> remember -> re-screen.

Rules this module enforces (see docs/GOVERNANCE.md):
  * Nothing above the client's review threshold is auto-cleared.
  * Every reviewer decision needs a named reviewer and a written reason.
  * A STRONG_MATCH is only closed (cleared or confirmed) when two different
    reviewers agree (four-eyes). Disagreement escalates.
  * A cleared false positive is remembered for that customer and that list
    entry, and stays suppressed only while neither side changes.
  * Every step is written to the hash-chained audit log.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from .audit import AuditLog
from .engine import Screener
from .models import ScreeningDecision, Subject, WatchlistEntry
from .policy import PolicyBook

ACTIONS = {"CLEAR", "CONFIRM", "ESCALATE"}
FINAL = {"CLEARED", "CONFIRMED", "ESCALATED"}
MIN_REASON = 15


class WorkflowError(Exception):
    pass


def _fp(obj) -> str:
    return hashlib.sha256(json.dumps(asdict(obj), sort_keys=True).encode()).hexdigest()[:16]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Workflow:
    def __init__(self, screener: Screener, policies: PolicyBook, state_dir: str | Path):
        self.screener = screener
        self.policies = policies
        self.state = Path(state_dir)
        self.state.mkdir(parents=True, exist_ok=True)
        self.audit = AuditLog(self.state / "audit.jsonl")
        self._cases_path = self.state / "cases.json"
        self._supp_path = self.state / "suppressions.json"
        self.cases: dict = self._read(self._cases_path)
        self.suppressions: dict = self._read(self._supp_path)

    # ---------- persistence ----------
    @staticmethod
    def _read(path: Path) -> dict:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def _save(self) -> None:
        self._cases_path.write_text(json.dumps(self.cases, indent=2, sort_keys=True), encoding="utf-8")
        self._supp_path.write_text(json.dumps(self.suppressions, indent=2, sort_keys=True), encoding="utf-8")

    # ---------- suppression of cleared false positives ----------
    @staticmethod
    def _supp_key(client_id: str, subject_id: str, entry_id: str) -> str:
        return f"{client_id}|{subject_id}|{entry_id}"

    def _apply_suppressions(self, subject: Subject, decision: ScreeningDecision,
                            entries_by_id: dict[str, WatchlistEntry]) -> ScreeningDecision:
        policy = self.policies.get(decision.client_id)
        kept = []
        for m in decision.matches:
            rec = self.suppressions.get(self._supp_key(decision.client_id, subject.subject_id, m.entry_id))
            entry = entries_by_id.get(m.entry_id)
            if rec and entry and rec["subject_fp"] == _fp(subject) and rec["entry_fp"] == _fp(entry):
                decision.suppressed.append(m.entry_id)
            else:
                kept.append(m)
        decision.matches = kept
        decision.top_score = kept[0].final_score if kept else 0.0
        if decision.top_score >= policy.strong_threshold:
            decision.outcome = "STRONG_MATCH"
        elif decision.top_score >= policy.review_threshold:
            decision.outcome = "POTENTIAL_MATCH"
        else:
            decision.outcome = "NO_MATCH"
        return decision

    # ---------- screening ----------
    def screen(self, subject: Subject, client_id: str, actor: str = "system",
               reason: str = "onboarding", screener: Screener | None = None) -> tuple[ScreeningDecision, str | None]:
        screener = screener or self.screener
        policy = self.policies.get(client_id)
        decision = screener.screen(subject, policy)
        decision = self._apply_suppressions(subject, decision, {e.entry_id: e for e in screener.entries})
        self.audit.append("screened", actor, {
            "reason": reason, "subject": asdict(subject), "client_id": client_id,
            "outcome": decision.outcome, "top_score": decision.top_score,
            "matches": [(m.entry_id, m.final_score, m.codes) for m in decision.matches],
            "suppressed": decision.suppressed,
            "list_version": decision.list_version, "policy_version": decision.policy_version,
        })
        case_id = None
        if decision.outcome != "NO_MATCH":
            case_id = self._open_case(subject, decision, actor, reason)
        self._save()
        return decision, case_id

    def _existing_case(self, subject: Subject, decision: ScreeningDecision) -> str | None:
        """An open or confirmed case for the same customer data, client and list entries."""
        entry_ids = sorted(m.entry_id for m in decision.matches)
        for c in self.cases.values():
            if (c["decision"]["client_id"] == decision.client_id
                    and c["subject"]["subject_id"] == subject.subject_id
                    and c["subject_fp"] == _fp(subject)
                    and sorted(m["entry_id"] for m in c["decision"]["matches"]) == entry_ids
                    and c["status"] in {"OPEN", "PENDING_SECOND_REVIEW", "CONFIRMED", "ESCALATED"}):
                return c["case_id"]
        return None

    def _open_case(self, subject: Subject, decision: ScreeningDecision, actor: str, reason: str) -> str:
        existing = self._existing_case(subject, decision)
        if existing:
            self.audit.append("case_deduplicated", actor, {"case_id": existing, "subject_id": subject.subject_id,
                                                           "trigger": reason})
            return existing
        case_id = f"C-{len(self.cases) + 1:04d}"
        self.cases[case_id] = {
            "case_id": case_id, "status": "OPEN", "opened_at": _now(), "trigger": reason,
            "subject": asdict(subject), "subject_fp": _fp(subject),
            "decision": decision.to_dict(), "reviews": [], "pending_action": None,
        }
        self.audit.append("case_opened", actor, {"case_id": case_id, "subject_id": subject.subject_id,
                                                 "outcome": decision.outcome, "trigger": reason})
        return case_id

    # ---------- human review ----------
    def decide(self, case_id: str, reviewer: str, action: str, reason: str) -> dict:
        action = action.upper()
        if case_id not in self.cases:
            raise WorkflowError(f"unknown case {case_id}")
        case = self.cases[case_id]
        if case["status"] in FINAL:
            raise WorkflowError(f"{case_id} is already {case['status']}")
        if action not in ACTIONS:
            raise WorkflowError(f"action must be one of {sorted(ACTIONS)}")
        if not reviewer.strip():
            raise WorkflowError("a named reviewer is required")
        if len(reason.strip()) < MIN_REASON:
            raise WorkflowError(f"reason must be at least {MIN_REASON} characters: say what evidence you used")
        if any(r["reviewer"] == reviewer for r in case["reviews"]):
            raise WorkflowError(f"{reviewer} has already reviewed {case_id}; a second reviewer must be someone else")

        case["reviews"].append({"reviewer": reviewer, "action": action, "reason": reason, "ts": _now()})
        strong = case["decision"]["outcome"] == "STRONG_MATCH"

        if action == "ESCALATE":
            case["status"] = "ESCALATED"
        elif not strong:
            case["status"] = "CLEARED" if action == "CLEAR" else "CONFIRMED"
        elif case["status"] == "OPEN":
            case["status"] = "PENDING_SECOND_REVIEW"
            case["pending_action"] = action
        elif case["pending_action"] == action:
            case["status"] = "CLEARED" if action == "CLEAR" else "CONFIRMED"
        else:
            case["status"] = "ESCALATED"  # four-eyes disagreement

        if case["status"] == "CLEARED":
            self._remember_cleared(case)
        self.audit.append("case_reviewed", reviewer, {"case_id": case_id, "action": action,
                                                      "reason": reason, "new_status": case["status"]})
        self._save()
        return case

    def _remember_cleared(self, case: dict) -> None:
        entries = {e.entry_id: e for e in self.screener.entries}
        client = case["decision"]["client_id"]
        subj = case["subject"]["subject_id"]
        for m in case["decision"]["matches"]:
            entry = entries.get(m["entry_id"])
            if entry is None:
                continue
            self.suppressions[self._supp_key(client, subj, m["entry_id"])] = {
                "subject_fp": case["subject_fp"], "entry_fp": _fp(entry), "case_id": case["case_id"],
            }

    # ---------- re-screening ----------
    def rescreen_on_list_update(self, new_entries: list[WatchlistEntry], new_version: str,
                                customers: list[tuple[str, Subject]], actor: str = "system") -> dict:
        """Screen the existing customer book against only what changed in the list."""
        old = {e.entry_id: e for e in self.screener.entries}
        new = {e.entry_id: e for e in new_entries}
        added = [e for i, e in new.items() if i not in old]
        changed = [e for i, e in new.items() if i in old and old[i] != e]
        removed = [i for i in old if i not in new]
        delta = Screener(added + changed, new_version)
        self.audit.append("list_updated", actor, {
            "from": self.screener.list_version, "to": new_version,
            "added": [e.entry_id for e in added], "changed": [e.entry_id for e in changed], "removed": removed,
        })
        self.screener = Screener(new_entries, new_version)
        before = set(self.cases)
        opened, existing = [], []
        for client_id, subject in customers:
            decision, case_id = self.screen(subject, client_id, actor, reason="list_update", screener=delta)
            if case_id:
                (existing if case_id in before else opened).append(case_id)
        return {"added": len(added), "changed": len(changed), "removed": len(removed),
                "customers_screened": len(customers), "cases_opened": opened,
                "already_open": sorted(set(existing))}
