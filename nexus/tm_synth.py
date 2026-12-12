"""Synthetic transactions with injected typologies, innocent look-alikes, labels, and backtesting.

Everything is invented. The labels are ours, so every number computed from this data is "own test on synthetic
data", not evidence of real-world detection. Deterministic for a given seed.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone

from . import tm

END = datetime(2026, 11, 30, 18, 0, tzinfo=timezone.utc)
TYPOLOGIES = ["structuring", "rapid_in_out", "mule_fan_in", "fan_out", "high_risk_country", "dormant", "profile_deviation", "round_amounts"]
LOOKALIKES = ["landlord", "payroll_company", "house_purchase"]


class _B:
    def __init__(self, ref, rng):
        self.ref, self.rng, self.tx = ref, rng, []

    def add(self, when, direction, amount, cp, country="SE"):
        n = len(self.tx) + 1
        self.tx.append({"event_id": f"{self.ref}-{n:03d}", "customer_ref": self.ref, "direction": direction,
                        "amount": round(amount, 2), "currency": "EUR", "booked_at": tm.iso(when),
                        "counterparty": cp, "counterparty_country": country, "channel": "bank_transfer"})


def _days(rng, n, span, end=END):
    return sorted(end - timedelta(days=rng.uniform(0, span), hours=rng.uniform(0, 20)) for _ in range(n))


def _benign(b: _B, kind: str, rng, span=120):
    if kind == "retail":
        for m in range(span // 30 + 1):
            b.add(END - timedelta(days=m * 30 + 5), "IN", rng.uniform(2500, 4500), "EMPLOYER")
            b.add(END - timedelta(days=m * 30 + 29), "OUT", rng.uniform(800, 1500), "LANDLORD")
        for d in _days(rng, rng.randint(14, 24), span):
            b.add(d, "OUT", rng.uniform(5, 250), f"SHOP{rng.randint(1, 40)}")
    else:  # sme
        for d in _days(rng, rng.randint(18, 28), span):
            b.add(d, "IN", rng.uniform(500, 8000), f"CLIENT{rng.randint(1, 15)}")
        for d in _days(rng, rng.randint(14, 22), span):
            b.add(d, "OUT", rng.uniform(300, 6000), f"SUPPLIER{rng.randint(1, 12)}")


def _inject(b: _B, typ: str, rng):
    e = END - timedelta(days=rng.uniform(1, 6))
    if typ == "structuring":
        for i in range(rng.randint(5, 7)):
            b.add(e - timedelta(days=i * 1.5), "OUT", rng.uniform(9200, 9900), f"MULE{i}")
    elif typ == "rapid_in_out":
        for i in range(3):
            t0 = e - timedelta(days=i * 4)
            b.add(t0, "IN", 20000 + rng.uniform(0, 3000), f"SRC{i}")
            b.add(t0 + timedelta(hours=2), "OUT", 15000 + rng.uniform(0, 1500), f"DST{i}")
            b.add(t0 + timedelta(hours=3), "OUT", 3000 + rng.uniform(0, 800), f"DST{i}b")
    elif typ == "mule_fan_in":
        for i in range(rng.randint(8, 12)):
            b.add(e - timedelta(hours=i * 5), "IN", rng.uniform(200, 900), f"SENDER{i}")
        b.add(e + timedelta(hours=1), "OUT", 5200, "CASHOUT")
    elif typ == "fan_out":
        for i in range(rng.randint(9, 12)):
            b.add(e - timedelta(hours=i), "OUT", rng.uniform(300, 900), f"NEWBEN{i}")
    elif typ == "high_risk_country":
        for i, c in enumerate(rng.sample(["IR", "SY", "KP", "AF"], 2)):
            b.add(e - timedelta(days=i), "OUT", rng.uniform(1500, 6000), f"FOREIGN{i}", c)
    elif typ == "dormant":
        b.tx = [x for x in b.tx if x["booked_at"] < tm.iso(END - timedelta(days=260))]
        b.add(e, "IN", 15000 + rng.uniform(0, 5000), "UNKNOWN1")
        b.add(e + timedelta(hours=30), "OUT", 14000, "UNKNOWN2")
    elif typ == "profile_deviation":
        for d in _days(rng, 8, 6, END):
            b.add(d, "OUT", rng.uniform(3500, 6000), f"BIGSPEND{rng.randint(1, 5)}")
    elif typ == "round_amounts":
        for i in range(6):
            b.add(e - timedelta(days=i * 3), "OUT", rng.choice([5000, 10000, 7000, 6000]), f"R{i}")


def _lookalike(b: _B, typ: str, rng):
    e = END - timedelta(days=2)
    if typ == "landlord":
        for i in range(8):
            b.add(e - timedelta(hours=i * 8), "IN", rng.uniform(700, 1400), f"TENANT{i}")
    elif typ == "payroll_company":
        for i in range(14):
            b.add(e - timedelta(minutes=i * 7), "OUT", rng.uniform(2200, 4200), f"EMPLOYEE{i}")
    elif typ == "house_purchase":
        b.add(e, "OUT", 62000 + rng.uniform(0, 20000), "NOTARY")


def generate(seed: int = 7, n: int = 300) -> dict:
    rng = random.Random(seed)
    customers, labels = {}, {}
    n_sus, n_look = max(len(TYPOLOGIES), n // 10), max(len(LOOKALIKES), n // 20)
    for i in range(n):
        ref = f"S{i + 1:04d}"
        b = _B(ref, rng)
        if i < n_sus:
            typ = TYPOLOGIES[i % len(TYPOLOGIES)]
            _benign(b, "retail" if i % 2 else "sme", rng, 300 if typ == "dormant" else 120)
            _inject(b, typ, rng)
            labels[ref] = {"typology": typ, "lookalike": None}
        elif i < n_sus + n_look:
            typ = LOOKALIKES[i % len(LOOKALIKES)]
            _benign(b, "sme", rng)
            _lookalike(b, typ, rng)
            labels[ref] = {"typology": None, "lookalike": typ}
        else:
            _benign(b, "retail" if rng.random() < 0.65 else "sme", rng)
            labels[ref] = {"typology": None, "lookalike": None}
        customers[ref] = b.tx
    return {"customers": customers, "labels": labels, "seed": seed,
            "note": "Synthetic. Labels are ours. Metrics from this data are own tests, not real-world detection rates."}


def _run(data: dict, rules: list[dict], bands=None) -> dict:
    return {ref: tm.evaluate(tx, rules, bands=bands) for ref, tx in data["customers"].items()}


def _pr(flagged: set, positives: set, universe: set) -> dict:
    tp = len(flagged & positives)
    fp = len(flagged - positives)
    return {"flagged": len(flagged), "true_positives": tp, "false_positives": fp, "missed": len(positives - flagged),
            "precision": round(tp / len(flagged), 3) if flagged else None, "recall": round(tp / len(positives), 3) if positives else None}


def backtest(data: dict, rules: list[dict], bands=None) -> dict:
    """Evaluate every customer; per rule and overall precision/recall against our synthetic labels."""
    res = _run(data, rules, bands)
    pos = {r for r, l in data["labels"].items() if l["typology"]}
    allc = set(data["customers"])
    per_rule, fired_sets = [], {}
    for rule in rules:
        k = rule["key"]
        fired = {ref for ref, x in res.items() if any(y["rule_key"] == k and y["outcome"] == "FIRED" for y in x["rules"])}
        fired_sets[k] = fired
        per_rule.append({"rule_key": k, "mode": rule.get("_mode", "ACTIVE"), **_pr(fired, pos, allc)})
    alerted = {r for r, x in res.items() if x["band"] != "BELOW_ALERT"}
    redundant = [{"rule": a, "covered_by": b} for a in fired_sets for b in fired_sets
                 if a != b and fired_sets[a] and fired_sets[a] <= fired_sets[b] and (fired_sets[a] != fired_sets[b] or a > b)]
    by_typ = {}
    for t in TYPOLOGIES:
        members = {r for r, l in data["labels"].items() if l["typology"] == t}
        by_typ[t] = {"customers": len(members), "caught": len(members & alerted)}
    look = {t: {"customers": len(m), "alerted": len(m & alerted)} for t in LOOKALIKES
            for m in [{r for r, l in data["labels"].items() if l["lookalike"] == t}]}
    return {"customers": len(allc), "labelled_suspicious": len(pos), "overall": _pr(alerted, pos, allc), "per_rule": per_rule,
            "by_typology": by_typ, "lookalikes": look, "redundant": redundant, "note": data["note"], "results": res}


def sweep(data: dict, rule: dict, param: str, values: list) -> list[dict]:
    """Operating-point table: vary one parameter of one rule and show alerts versus labelled cases caught."""
    pos = {r for r, l in data["labels"].items() if l["typology"]}
    rows = []
    for v in values:
        r2 = {**rule, param: v}
        if rule["type"] == "aggregate" and param == "threshold":
            r2.pop("bands", None)
        flagged = {ref for ref, tx in data["customers"].items()
                   if any(y["outcome"] == "FIRED" for y in tm.evaluate(tx, [r2])["rules"])}
        rows.append({param: v, **_pr(flagged, pos, set(data["customers"]))})
    return rows
