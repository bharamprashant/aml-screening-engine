"""Name-search evaluation. Builds an index over tests/data/watchlist_names.json and runs every case in
tests/data/name_cases.csv through the same candidate generation + name scoring the system uses.

  Y  the listed entity must be retrieved (best name score >= retrieval threshold)
  N  it must NOT be retrieved (for ALL: nothing may be retrieved)
  G  known gap, A  ambiguous near miss: reported, never enforced

Prints recall per category, the false-positive rate, and every failure.   python scripts/eval_names.py [-v]
"""
from __future__ import annotations

import csv
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from amlscreen.matcher import compare_names  # noqa: E402
from nexus.domain import RefName, SourceRecord  # noqa: E402
from nexus.screening import _Index, _ETYPE  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "tests" / "data"
THRESHOLD = 75.0
NEG = ("near_miss_different_party", "clean_no_match", "holdout_negative", "holdout_clean")


def load(holdout=False):
    tag = {False: "", True: "holdout", "2": "holdout2"}.get(holdout, "")
    wl = json.load(open(DATA / ("watchlist_names.json" if not tag else f"watchlist_{tag}.json"), encoding="utf-8"))
    recs = [("EVAL", SourceRecord(source_ref=k, entity_ref=k, entity_type=v["type"], programme="EVAL",
                                  names=[RefName(full=n, kind="primary" if i == 0 else "alias") for i, n in enumerate(v["names"])]))
            for k, v in wl.items()]
    cases = list(csv.DictReader(open(DATA / ("name_cases.csv" if not tag else f"{tag}_cases.csv"), encoding="utf-8")))
    return _Index.from_records(recs), cases


def retrieve(index: _Index, query: str, etype: str) -> dict[str, float]:
    """entity_ref -> best name score, for candidates at or above the retrieval threshold."""
    out = {}
    for ref in index.candidates(query, etype):
        best = 0.0
        for _, rec in index.entities[ref]:
            for n in rec.names:
                best = max(best, compare_names(query, n.full, _ETYPE.get(etype, "individual")).score)
        if best >= THRESHOLD:
            out[ref] = best
    return out


def run(holdout=False):
    index, cases = load(holdout)
    etypes = {e: r[0][1].entity_type for e, r in index.entities.items()}
    stats = defaultdict(lambda: [0, 0])          # category -> [passed, total]
    fails, gaps, lat = [], [], []
    for c in cases:
        if c["entity"] != "ALL":
            et = etypes[c["entity"]]
        else:      # clean-name negatives: organisations carry a legal form
            legal = (" AB", " Ltd", " GmbH", " LLC", " AS", " SIA", " SL", " KK", " Oy", " Lda", " SA", " Pte", " Inc", " SRL", " Co")
            et = "organisation" if c["query"].endswith(legal) or c["query"].rstrip(".").endswith(legal) else "person"
        t0 = time.perf_counter()
        got = retrieve(index, c["query"], et)
        lat.append((time.perf_counter() - t0) * 1000)
        if c["expect"] == "Y":
            ok = c["entity"] in got
        elif c["expect"] == "N":
            ok = (not got) if c["entity"] == "ALL" else (c["entity"] not in got)
        else:                                    # G (known gap) or A (ambiguous): reported, never enforced
            gaps.append((c, got))
            continue
        stats[c["category"]][1] += 1
        stats[c["category"]][0] += ok
        if not ok:
            fails.append((c, got))
    lat.sort()
    return stats, fails, gaps, lat


if __name__ == "__main__":
    stats, fails, gaps, lat = run("2" if "--holdout2" in sys.argv else "--holdout" in sys.argv)
    tp = sum(v[0] for k, v in stats.items() if k not in NEG)
    tn = sum(v[1] for k, v in stats.items() if k not in NEG)
    print(f"{'category':38}{'pass':>6}{'total':>7}{'rate':>8}")
    for k in sorted(stats):
        p, t = stats[k]
        print(f"{k:38}{p:>6}{t:>7}{100*p/t:>7.1f}%")
    neg = [(k, v) for k, v in stats.items() if k in NEG]
    fp = sum(v[1] - v[0] for _, v in neg)
    nt = sum(v[1] for _, v in neg)
    print(f"\nRECALL (should be found): {tp}/{tn} = {100*tp/tn:.1f}%")
    print(f"FALSE POSITIVES (should not be found): {fp}/{nt} = {100*fp/nt:.1f}%")
    print(f"latency per query: median {lat[len(lat)//2]:.1f} ms, p95 {lat[int(len(lat)*.95)]:.1f} ms")
    print(f"known gaps measured: {len(gaps)}; found anyway: {sum(1 for _, g in gaps if g)}")
    if "-v" in sys.argv or "--fails" in sys.argv:
        for c, got in fails:
            print(f"FAIL {c['id']} [{c['category']}] {c['query']!r} want {c['expect']} {c['entity']} got {({k: round(v) for k, v in got.items()})}  {c['note']}")
