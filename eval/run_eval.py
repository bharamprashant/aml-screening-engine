"""Measure what matters in screening: true hits caught vs. false alerts raised.

    python -m eval.run_eval                 # print results
    python -m eval.run_eval --write         # also write eval/RESULTS.md
    python -m eval.run_eval --show-errors   # list every miss and false alert with its codes

Compares three approaches on the same labelled queries:
  1. exact     : normalised name equals a listed name or alias (what many
                 teams start with)
  2. fuzzy     : one Jaro-Winkler score on the whole name >= 0.85, no DOB
  3. engine    : this repo, under each client policy in config/clients.json

All data is synthetic and written by the same author as the engine, so the
numbers show how the design behaves, not how it would perform on a real
customer book. See the README section "What the numbers do and don't show".
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

from amlscreen.engine import Screener
from amlscreen.models import Subject
from amlscreen.normalize import fold
from amlscreen.policy import PolicyBook
from amlscreen.similarity import jaro_winkler
from amlscreen.watchlist import load_csv

ROOT = Path(__file__).resolve().parent.parent


def load_queries(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def exact_baseline(q: dict, entries) -> list[str]:
    fq = fold(q["name"])
    return [e.entry_id for e in entries if e.entity_type == q["entity_type"]
            and any(fold(n) == fq for n, _ in e.names())]


def fuzzy_baseline(q: dict, entries, threshold: float = 0.85) -> list[str]:
    fq = fold(q["name"])
    return [e.entry_id for e in entries if e.entity_type == q["entity_type"]
            and max(jaro_winkler(fq, fold(n)) for n, _ in e.names()) >= threshold]


def score(name: str, queries, flagged_fn, eligible_categories, entries) -> dict:
    cat = {e.entry_id: e.category for e in entries}
    tp = fn = fa = tn = 0
    misses, false_alerts = [], []
    for q in queries:
        exp = q["expected_entry_id"]
        if exp and cat[exp] not in eligible_categories:
            continue
        hits, detail = flagged_fn(q)
        if exp:
            if exp in hits:
                tp += 1
            else:
                fn += 1
                misses.append((q, detail))
        else:
            if hits:
                fa += 1
                false_alerts.append((q, detail))
            else:
                tn += 1
    pos, neg = tp + fn, fa + tn
    return {
        "name": name, "tp": tp, "fn": fn, "fa": fa, "tn": tn,
        "recall": tp / pos if pos else 0.0,
        "false_alert_rate": fa / neg if neg else 0.0,
        "alerts": tp + fa,
        "precision": tp / (tp + fa) if (tp + fa) else 0.0,
        "misses": misses, "false_alerts": false_alerts,
    }


def run(exhaustive: bool = False) -> tuple[list[dict], dict]:
    entries, version = load_csv(ROOT / "data" / "watchlist_v1.csv")
    queries = load_queries(ROOT / "eval" / "labelled_queries.csv")
    book = PolicyBook.load(ROOT / "config" / "clients.json")
    screener = Screener(entries, version)
    all_cats = ("sanctions", "pep", "ctf")
    rows = [
        score("exact-name baseline", queries, lambda q: (exact_baseline(q, entries), ""), all_cats, entries),
        score("whole-name fuzzy baseline (JW>=0.85)", queries,
              lambda q: (fuzzy_baseline(q, entries), ""), all_cats, entries),
    ]
    for cid, policy in book.policies.items():
        def flagged(q, policy=policy):
            s = Subject(q["query_id"], q["name"], q["entity_type"], q["dob"], q["nationality"])
            d = screener.screen(s, policy, exhaustive=exhaustive)
            hits = [m.entry_id for m in d.matches if m.final_score >= policy.review_threshold]
            top = d.matches[0] if d.matches else None
            detail = f"{top.entry_id} {top.final_score} {top.codes}" if top else "no candidate"
            return hits, detail
        rows.append(score(f"engine: {cid}", queries, flagged, policy.categories, entries))
    meta = {"list_version": version, "queries": len(queries),
            "positives": sum(1 for q in queries if q["expected_entry_id"]),
            "negatives": sum(1 for q in queries if not q["expected_entry_id"]),
            "exhaustive": exhaustive}
    return rows, meta


def table(rows: list[dict]) -> str:
    out = ["| Approach | True hits caught | Missed | False alerts | Recall | False-alert rate | Precision of alerts |",
           "|---|---|---|---|---|---|---|"]
    for r in rows:
        out.append(f"| {r['name']} | {r['tp']} | {r['fn']} | {r['fa']} | {r['recall']:.0%} | "
                   f"{r['false_alert_rate']:.0%} | {r['precision']:.0%} |")
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--show-errors", action="store_true")
    ap.add_argument("--exhaustive", action="store_true", help="score every entry, no candidate index")
    args = ap.parse_args()
    rows, meta = run(args.exhaustive)
    print(f"{meta['queries']} labelled queries ({meta['positives']} true matches, "
          f"{meta['negatives']} non-matches), list version {meta['list_version']}\n")
    print(table(rows))
    if args.show_errors:
        for r in rows:
            if not (r["misses"] or r["false_alerts"]):
                continue
            print(f"\n## {r['name']}")
            for q, d in r["misses"]:
                print(f"  MISS  {q['query_id']} {q['name']!r} ({q['scenario']}) -> {d}")
            for q, d in r["false_alerts"]:
                print(f"  ALERT {q['query_id']} {q['name']!r} ({q['scenario']}) -> {d}")
    if args.write:
        (ROOT / "eval" / "RESULTS.md").write_text(
            "# Evaluation results\n\n"
            f"Generated by `python -m eval.run_eval --write`. {meta['queries']} synthetic labelled queries "
            f"({meta['positives']} true matches, {meta['negatives']} non-matches) against "
            f"`data/watchlist_v1.csv` (version `{meta['list_version']}`). "
            "Recall for each policy counts only the list categories that policy screens "
            "(the wallet policy does not screen PEPs).\n\n"
            + table(rows) + "\n\n"
            "**Read with care:** the queries and the engine were written by the same author, "
            "the data is synthetic, and the set is small. These numbers show how the design "
            "behaves; they are not a benchmark against real customers or real lists.\n",
            encoding="utf-8")
        print("\nwrote eval/RESULTS.md")


if __name__ == "__main__":
    main()
