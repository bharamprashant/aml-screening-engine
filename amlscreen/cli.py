"""Command line: python -m amlscreen <command> ...

  screen     screen one name and, if it is not a clear miss, open a review case
  batch      screen a customer file (onboarding)
  rescreen   screen the customer book against what changed between two list versions
  cases      list or show review cases
  decide     record a reviewer decision on a case (CLEAR / CONFIRM / ESCALATE)
  audit      verify the hash-chained audit log
  codes      explain every match code
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

from . import codes as C
from .engine import Screener
from .models import Subject
from .policy import PolicyBook
from .watchlist import load_csv
from .workflow import Workflow, WorkflowError

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_LIST = ROOT / "data" / "watchlist_v1.csv"
DEFAULT_POLICY = ROOT / "config" / "clients.json"


def _workflow(args) -> Workflow:
    entries, version = load_csv(args.list)
    return Workflow(Screener(entries, version), PolicyBook.load(args.policy), args.state)


def _read_customers(path: str) -> list[tuple[str, Subject]]:
    with open(path, newline="", encoding="utf-8") as f:
        return [(r["client_id"], Subject(r["subject_id"], r["name"], r.get("entity_type") or "individual",
                                         r.get("dob", ""), r.get("nationality", "")))
                for r in csv.DictReader(f)]


def _print_decision(d, case_id, as_json: bool) -> None:
    if as_json:
        print(json.dumps({**d.to_dict(), "case_id": case_id}, indent=2))
        return
    print(f"{d.subject_id}: {d.outcome} (top score {d.top_score}) "
          f"[client {d.client_id}, list {d.list_version}, policy {d.policy_version}]")
    for m in d.matches:
        print(f"  {m.entry_id:6} {m.category:9} {m.final_score:5.1f}  '{m.matched_name}'  {', '.join(m.codes)}")
        for line in m.explanation:
            print(f"           - {line}")
    if d.suppressed:
        print(f"  suppressed (cleared before, unchanged since): {', '.join(d.suppressed)}")
    if case_id:
        print(f"  -> review case {case_id} opened")


def cmd_screen(args) -> int:
    wf = _workflow(args)
    s = Subject(args.id or "ad-hoc", args.name, args.type, args.dob or "", args.nationality or "")
    d, case_id = wf.screen(s, args.client, actor=args.actor)
    _print_decision(d, case_id, args.json)
    return 0


def cmd_batch(args) -> int:
    wf = _workflow(args)
    counts: dict[str, int] = {}
    for client_id, s in _read_customers(args.customers):
        d, case_id = wf.screen(s, client_id, actor=args.actor)
        counts[d.outcome] = counts.get(d.outcome, 0) + 1
        if d.outcome != "NO_MATCH":
            _print_decision(d, case_id, False)
    print("summary:", ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    return 0


def cmd_rescreen(args) -> int:
    old_entries, old_version = load_csv(args.old_list)
    wf = Workflow(Screener(old_entries, old_version), PolicyBook.load(args.policy), args.state)
    new_entries, new_version = load_csv(args.new_list)
    summary = wf.rescreen_on_list_update(new_entries, new_version, _read_customers(args.customers), args.actor)
    print(f"list {old_version} -> {new_version}: {summary['added']} added, {summary['changed']} changed, "
          f"{summary['removed']} removed; {summary['customers_screened']} customers screened against the delta only")
    print("new cases opened:", ", ".join(summary["cases_opened"]) or "none")
    if summary["already_open"]:
        print("hits already covered by an existing case:", ", ".join(summary["already_open"]))
    return 0


def cmd_cases(args) -> int:
    wf = _workflow(args)
    if args.case_id:
        print(json.dumps(wf.cases[args.case_id], indent=2))
        return 0
    for c in wf.cases.values():
        if args.status and c["status"] != args.status.upper():
            continue
        d = c["decision"]
        top = d["matches"][0] if d["matches"] else {}
        print(f"{c['case_id']}  {c['status']:22} {d['outcome']:15} {c['subject']['name']!r:32} "
              f"-> {top.get('entry_id', '-')} ({top.get('final_score', '-')})  trigger={c['trigger']}")
    return 0


def cmd_decide(args) -> int:
    wf = _workflow(args)
    try:
        case = wf.decide(args.case_id, args.reviewer, args.action, args.reason)
    except WorkflowError as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    print(f"{case['case_id']} is now {case['status']}")
    if case["status"] == "PENDING_SECOND_REVIEW":
        print("  strong match: a second, different reviewer must agree before it closes")
    return 0


def cmd_audit(args) -> int:
    wf = _workflow(args)
    ok, msg = wf.audit.verify()
    print(("OK: " if ok else "BROKEN: ") + msg)
    return 0 if ok else 1


def cmd_codes(_args) -> int:
    for code, desc in C.DESCRIPTIONS.items():
        print(f"{code:20} {desc}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="amlscreen", description="Explainable AML/PEP/CTF name screening")
    p.add_argument("--list", default=str(DEFAULT_LIST), help="watchlist CSV")
    p.add_argument("--policy", default=str(DEFAULT_POLICY), help="client policy JSON")
    p.add_argument("--state", default=".amlstate", help="folder for cases, suppressions and audit log")
    p.add_argument("--actor", default="system")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("screen")
    s.add_argument("--name", required=True)
    s.add_argument("--client", required=True)
    s.add_argument("--dob")
    s.add_argument("--nationality")
    s.add_argument("--type", default="individual", choices=["individual", "entity"])
    s.add_argument("--id")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_screen)

    b = sub.add_parser("batch")
    b.add_argument("--customers", required=True)
    b.set_defaults(fn=cmd_batch)

    r = sub.add_parser("rescreen")
    r.add_argument("--old-list", required=True)
    r.add_argument("--new-list", required=True)
    r.add_argument("--customers", required=True)
    r.set_defaults(fn=cmd_rescreen)

    c = sub.add_parser("cases")
    c.add_argument("case_id", nargs="?")
    c.add_argument("--status")
    c.set_defaults(fn=cmd_cases)

    d = sub.add_parser("decide")
    d.add_argument("case_id")
    d.add_argument("--action", required=True, choices=["CLEAR", "CONFIRM", "ESCALATE", "clear", "confirm", "escalate"])
    d.add_argument("--reviewer", required=True)
    d.add_argument("--reason", required=True)
    d.set_defaults(fn=cmd_decide)

    a = sub.add_parser("audit")
    a.add_argument("action", choices=["verify"])
    a.set_defaults(fn=cmd_audit)

    k = sub.add_parser("codes")
    k.set_defaults(fn=cmd_codes)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.fn(args)
