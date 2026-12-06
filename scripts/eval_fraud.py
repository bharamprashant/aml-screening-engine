"""Evaluate Fraud Hunter on synthetic applications arriving one by one.

Each application is assessed against the book of earlier ones. A flagged fraud application is then
marked CONFIRMED_FRAUD (a reviewer confirmed it); a flagged benign one is marked CLEARED. Unflagged ones stay OPEN.
Reports detection by position in the ring (the first member cannot be found by links), false alerts on
benign people (split by innocent overlap type), and review load.

    python scripts/eval_fraud.py [seed]
"""
from __future__ import annotations

import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from nexus import fraud, fraud_synth  # noqa: E402

KEY = b"eval-key"


def run(seed: int = 7, n_benign: int = 500, n_rings: int = 14) -> dict:
    apps = fraud_synth.Gen(seed).build(n_benign, n_rings)
    book = fraud.Book()
    t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
    res = defaultdict(Counter)
    flagged_total = 0
    for i, a in enumerate(apps):
        n = fraud.normalise(a.inp)
        ids = fraud.hash_ids(KEY, n["ids"])
        ts = t0 + timedelta(minutes=30 * i)
        app = fraud.App(a.ref, ts, ids, "OPEN", a.inp.get("country"), a.inp.get("company_age_days"), a.inp.get("entity_type", "person"))
        r = fraud.assess(book, app, flags=n["flags"], now=ts)
        flagged = r["band"] in ("MEDIUM", "HIGH")
        flagged_total += flagged
        if a.label == "fraud":
            pos = "first" if a.index_in_group == 0 else "later"
            res[f"fraud_{pos}"]["n"] += 1
            res[f"fraud_{pos}"]["flagged"] += flagged
            res[f"fraud_{pos}"]["low_or_more"] += r["band"] != "CLEAR"
        else:
            tag = a.tags[0] if a.tags else "plain"
            res[f"benign_{tag}"]["n"] += 1
            res[f"benign_{tag}"]["flagged"] += flagged
        app.status = ("CONFIRMED_FRAUD" if a.label == "fraud" else "CLEARED") if flagged else "OPEN"
        book.add(app)
    benign_n = sum(v["n"] for k, v in res.items() if k.startswith("benign"))
    benign_f = sum(v["flagged"] for k, v in res.items() if k.startswith("benign"))
    return {"rows": dict(res), "total": len(apps), "flagged_total": flagged_total,
            "benign_n": benign_n, "benign_flagged": benign_f,
            "later_recall": res["fraud_later"]["flagged"] / max(res["fraud_later"]["n"], 1),
            "first_recall": res["fraud_first"]["flagged"] / max(res["fraud_first"]["n"], 1),
            "benign_fp": benign_f / max(benign_n, 1)}


if __name__ == "__main__":
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 7
    o = run(seed)
    for k, v in sorted(o["rows"].items()):
        print(f"{k:28s} n={v['n']:4d} flagged={v['flagged']:4d} ({v['flagged'] / v['n']:.0%})")
    print(f"\napplications {o['total']}, flagged for review {o['flagged_total']} ({o['flagged_total'] / o['total']:.1%})")
    print(f"fraud, later ring members detected: {o['later_recall']:.1%}")
    print(f"fraud, first ring member detected:  {o['first_recall']:.1%} (expected low: nothing to link to yet)")
    print(f"benign flagged for review:          {o['benign_flagged']}/{o['benign_n']} = {o['benign_fp']:.1%}")
