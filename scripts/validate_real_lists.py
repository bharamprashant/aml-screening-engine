"""Validate the adapters against the real official lists and measure the engine on them.

Run where the internet is reachable (the `real-lists` GitHub Actions job does this daily):

    python scripts/validate_real_lists.py UN EU OFAC

For each list it reports what was parsed, and runs a self-retrieval check: take a sample of
listed persons, screen their primary name with nothing else, and check the right record
is among the candidates (recall), plus latency. Nothing raw is committed; the summary goes
to stdout, $GITHUB_STEP_SUMMARY and docs/evidence/real-lists-latest.json (as an artifact).

This measures retrieval on names exactly as listed and their aliases. It does NOT measure
recall on misspelled or transliterated real names (no labelled real set exists here) and
says nothing about false-positive rates on a real customer book.
"""

from __future__ import annotations

import json
import os
import random
import statistics
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from nexus import screening, sources  # noqa: E402
from nexus.__main__ import ADAPTERS, OFFICIAL_URLS, download  # noqa: E402
from nexus.db import Tenant, make_engine, make_sessionmaker  # noqa: E402
from nexus.domain import ScreeningRequestIn  # noqa: E402
from nexus.fixtures import create_tenant  # noqa: E402
from nexus.policy import SourceRequirement, TenantPolicy  # noqa: E402

SAMPLE = int(os.environ.get("NEXUS_SAMPLE", "200"))


def check(authority: str) -> dict:
    t0 = time.time()
    data = download(OFFICIAL_URLS[authority])
    dl = time.time() - t0
    snap = ADAPTERS[authority].parse(data)
    recs = snap.records
    persons = [r for r in recs if r.entity_type == "person"]
    out = {"authority": authority, "version": snap.version, "bytes": len(data), "download_s": round(dl, 1),
           "records": len(recs), "persons": len(persons), "organisations": len(recs) - len(persons),
           "with_dob": sum(bool(r.dobs) for r in persons), "with_nationality": sum(bool(r.nationalities) for r in persons),
           "with_identifier": sum(bool(r.identifiers) for r in recs),
           "aliases": sum(max(len(r.names) - 1, 0) for r in recs),
           "non_latin_names": sum(1 for r in recs for n in r.names if not n.full.isascii())}
    tmp = tempfile.mkdtemp()
    S = make_sessionmaker(make_engine(f"sqlite:///{tmp}/v.db"))
    with S.begin() as s:
        sources.register_source(s, authority, "snapshot")
        res = sources.ingest(s, snap, actor="validator")
        out["ingest_status"] = res["status"]
        create_tenant(s, TenantPolicy(tenant_id="v", required_sources=[SourceRequirement(authority=authority)],
                                      categories=["sanctions"]), "validator")
    random.seed(42)
    sample = random.sample(persons, min(SAMPLE, len(persons)))
    found, lat, cand_counts = 0, [], []
    with S.begin() as s:
        t = s.get(Tenant, "v")
        for i, r in enumerate(sample):
            name = r.names[0].full
            cust = screening.upsert_customer(s, t, ScreeningRequestIn(customer_ref=f"v{i}", name=name[:300]))
            a = time.perf_counter()
            scr = screening.run(s, t, cust, trigger="validation", actor="validator", persist=False)
            lat.append((time.perf_counter() - a) * 1000)
            ents = [c["entity_ref"] for c in scr.result["candidates"]]
            cand_counts.append(len(ents))
            found += r.entity_ref in ents
    out["self_retrieval"] = {"sample": len(sample), "found": found,
                             "recall": round(found / len(sample), 4) if sample else None,
                             "median_candidates": statistics.median(cand_counts) if cand_counts else None,
                             "p95_latency_ms": round(sorted(lat)[int(0.95 * (len(lat) - 1))], 1) if lat else None,
                             "median_latency_ms": round(statistics.median(lat), 1) if lat else None}
    return out


def main(argv: list[str]) -> int:
    auths = argv or list(ADAPTERS)
    results, failed = [], False
    for a in auths:
        try:
            results.append(check(a))
        except Exception as e:  # report, keep going with the other lists
            failed = True
            results.append({"authority": a, "error": f"{type(e).__name__}: {e}"})
    lines = ["| List | Version | Records | Persons | Orgs | Persons with DOB | With nationality | With identifier | Aliases | Ingest | Self-retrieval | Median / p95 ms |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in results:
        if "error" in r:
            lines.append(f"| {r['authority']} | ERROR: {r['error'][:120]} |||||||||||")
            continue
        sr = r["self_retrieval"]
        lines.append(f"| {r['authority']} | {r['version'][:25]} | {r['records']} | {r['persons']} | {r['organisations']} | "
                     f"{r['with_dob']} | {r['with_nationality']} | {r['with_identifier']} | {r['aliases']} | {r['ingest_status']} | "
                     f"{sr['found']}/{sr['sample']} ({sr['recall']:.1%}) | {sr['median_latency_ms']} / {sr['p95_latency_ms']} |")
    md = "## Real official lists: adapter validation\n\n" + "\n".join(lines) + "\n"
    print(md)
    print(json.dumps(results, indent=2))
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        Path(os.environ["GITHUB_STEP_SUMMARY"]).write_text(md)
    Path("docs/evidence").mkdir(parents=True, exist_ok=True)
    Path("docs/evidence/real-lists-latest.json").write_text(json.dumps(results, indent=2))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
