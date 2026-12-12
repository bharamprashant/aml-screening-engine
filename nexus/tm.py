"""Transaction-monitoring engine: pure functions, no database, no network.

Design (from the 2026-12 benchmark of ~33 platforms, docs/research/transaction-monitoring-landscape.md):
* A rule is data (JSON), not code: type, parameters, a score, optional bands. Unknown keys are rejected.
* Four rule types cover the starter catalogue: `aggregate` (count / sum / max / avg / distinct_count over a
  rolling window, with filters), `rapid_in_out`, `dormant`, `profile_deviation`.
* A rule returns FIRED, NOT_FIRED or NOT_EVALUATED. NOT_EVALUATED (for example too little history) is never
  treated as "nothing found": the result says it is incomplete.
* Scores add up (negative scores allowed); bands decide the alert, never a decline. No payment is blocked.
* Every fired rule cites the transaction ids behind it; `narrate()` turns that into a cited summary (T1, T2...)
  and abstains where a rule could not be evaluated.
* Opening parameter values are illustrative (taken from published vendor libraries). Calibrate before any real use.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

MODES = ("DRAFT", "SHADOW", "ACTIVE", "RETIRED")
TYPES = ("aggregate", "rapid_in_out", "dormant", "profile_deviation")
METRICS = ("count", "sum", "max", "avg", "distinct_count")
FILTER_KEYS = {"amount_gte", "amount_lt", "amount_between", "round_multiple", "countries_in"}
COMMON = {"key", "title", "family", "type", "score", "note"}
PARAMS = {
    "aggregate": {"metric", "field", "direction", "window_days", "window_hours", "filter", "threshold", "bands", "scan_days"},
    "rapid_in_out": {"window_hours", "min_out_ratio", "min_amount", "scan_days"},
    "dormant": {"gap_days", "min_amount"},
    "profile_deviation": {"window_days", "baseline_days", "multiplier", "min_amount", "min_history_days", "min_baseline_txns"},
}
DEFAULT_BANDS = {"review": 40, "high": 70}


def parse_time(v) -> datetime:
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def iso(d: datetime) -> str:
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ------------------------------------------------------------------ rule validation

def validate_rule(d: dict) -> list[str]:
    errs: list[str] = []
    if not isinstance(d, dict):
        return ["rule must be an object"]
    t = d.get("type")
    if t not in TYPES:
        return [f"type must be one of {', '.join(TYPES)}"]
    allowed = COMMON | PARAMS[t]
    errs += [f"unknown field '{k}'" for k in d if k not in allowed]
    key = d.get("key")
    if not isinstance(key, str) or not (2 <= len(key) <= 60) or not key.replace("_", "").isalnum():
        errs.append("key must be 2-60 letters, digits or underscores")
    if not isinstance(d.get("title"), str) or not d.get("title"):
        errs.append("title is required")
    sc = d.get("score")
    if not isinstance(sc, int) or isinstance(sc, bool) or not -50 <= sc <= 100:
        errs.append("score must be an integer from -50 to 100")

    def num(name, lo=None, hi=None, required=False):
        v = d.get(name)
        if v is None:
            if required:
                errs.append(f"{name} is required")
            return
        if isinstance(v, bool) or not isinstance(v, (int, float)) or (lo is not None and v < lo) or (hi is not None and v > hi):
            errs.append(f"{name} must be a number" + (f" from {lo}" if lo is not None else "") + (f" to {hi}" if hi is not None else ""))

    if t == "aggregate":
        if d.get("metric") not in METRICS:
            errs.append(f"metric must be one of {', '.join(METRICS)}")
        if d.get("metric") in ("sum", "max", "avg", "count") and d.get("field") not in (None, "amount"):
            errs.append("field must be 'amount' (or omitted) for this metric")
        if d.get("metric") == "distinct_count" and d.get("field") not in ("counterparty", "counterparty_country"):
            errs.append("distinct_count needs field 'counterparty' or 'counterparty_country'")
        if d.get("direction") not in (None, "IN", "OUT"):
            errs.append("direction must be IN or OUT")
        if (d.get("window_days") is None) == (d.get("window_hours") is None):
            errs.append("give exactly one of window_days or window_hours")
        num("window_days", 0.01, 365)
        num("window_hours", 0.1, 8760)
        num("scan_days", 1, 365)
        f = d.get("filter") or {}
        if not isinstance(f, dict):
            errs.append("filter must be an object")
        else:
            errs += [f"unknown filter '{k}'" for k in f if k not in FILTER_KEYS]
            if "amount_between" in f and not (isinstance(f["amount_between"], list) and len(f["amount_between"]) == 2):
                errs.append("amount_between must be [low, high]")
            if "countries_in" in f and not (isinstance(f["countries_in"], list) and all(isinstance(c, str) and len(c) == 2 for c in f["countries_in"])):
                errs.append("countries_in must be a list of two-letter codes")
        bands = d.get("bands")
        if bands is not None:
            if not (isinstance(bands, list) and bands and all(isinstance(b, dict) and set(b) <= {"min", "score", "reason"} and isinstance(b.get("min"), (int, float)) and isinstance(b.get("score"), int) for b in bands)):
                errs.append("bands must be a list of {min, score, reason}")
        elif d.get("threshold") is None:
            errs.append("threshold (or bands) is required")
        num("threshold", 0)
    elif t == "rapid_in_out":
        num("window_hours", 0.1, 720, True)
        num("min_out_ratio", 0.05, 1.0, True)
        num("min_amount", 0)
        num("scan_days", 1, 365)
    elif t == "dormant":
        num("gap_days", 7, 3650, True)
        num("min_amount", 0)
    elif t == "profile_deviation":
        num("window_days", 1, 90, True)
        num("baseline_days", 14, 730, True)
        num("multiplier", 1.5, 1000, True)
        num("min_amount", 0)
        num("min_history_days", 1, 730)
        num("min_baseline_txns", 1, 10000)
    return errs


# ------------------------------------------------------------------ helpers

def _matches(tx: dict, f: dict) -> bool:
    a = tx["amount"]
    if "amount_gte" in f and a < f["amount_gte"]:
        return False
    if "amount_lt" in f and a >= f["amount_lt"]:
        return False
    if "amount_between" in f and not (f["amount_between"][0] <= a <= f["amount_between"][1]):
        return False
    if "round_multiple" in f and (a % f["round_multiple"] != 0):
        return False
    if "countries_in" in f and (tx.get("counterparty_country") or "").upper() not in {c.upper() for c in f["countries_in"]}:
        return False
    return True


def _prep(txns: list[dict]) -> list[dict]:
    out = []
    for x in txns:
        y = dict(x)
        y["t"] = parse_time(x["booked_at"])
        out.append(y)
    out.sort(key=lambda z: (z["t"], z["event_id"]))
    return out


def _result(rule: dict, outcome: str, **kw) -> dict:
    return {"rule_key": rule["key"], "version": rule.get("_version", 1), "mode": rule.get("_mode", "ACTIVE"),
            "title": rule["title"], "family": rule.get("family", ""), "type": rule["type"], "outcome": outcome,
            "score": kw.pop("score", 0), "reason": kw.pop("reason", ""), "metric": kw.pop("metric", None),
            "threshold": kw.pop("threshold", None), "txn_ids": kw.pop("txn_ids", [])}


def _metric(name: str, field: str | None, sub: list[dict]) -> float:
    if not sub:
        return 0.0
    if name == "count":
        return float(len(sub))
    if name == "sum":
        return round(sum(x["amount"] for x in sub), 2)
    if name == "max":
        return max(x["amount"] for x in sub)
    if name == "avg":
        return round(sum(x["amount"] for x in sub) / len(sub), 2)
    fld = field or "counterparty"
    return float(len({x.get(fld) for x in sub if x.get(fld)}))


# ------------------------------------------------------------------ rule evaluators (return a result dict)

def _eval_aggregate(rule: dict, tx: list[dict], as_of: datetime) -> dict:
    flt = rule.get("filter") or {}
    d = rule.get("direction")
    pool = [x for x in tx if (not d or x["direction"] == d) and _matches(x, flt)]
    win = timedelta(hours=rule["window_hours"]) if rule.get("window_hours") else timedelta(days=rule["window_days"])
    scan_from = as_of - timedelta(days=rule.get("scan_days", 90))
    bands = sorted(rule.get("bands") or [], key=lambda b: b["min"])
    threshold = bands[0]["min"] if bands else rule["threshold"]
    best_val, best_sub, j = 0.0, [], 0
    for i, x in enumerate(pool):
        if x["t"] < scan_from:
            continue
        while pool[j]["t"] <= x["t"] - win:
            j += 1
        sub = pool[j:i + 1]
        v = _metric(rule["metric"], rule.get("field"), sub)
        if v > best_val:
            best_val, best_sub = v, sub
    if best_val >= threshold and best_sub:
        score, why = rule["score"], f"{rule['metric']} {best_val:g} >= {threshold:g}"
        for b in bands:
            if best_val >= b["min"]:
                score, why = b["score"], b.get("reason") or why
        return _result(rule, "FIRED", score=score, reason=why, metric=best_val, threshold=threshold,
                       txn_ids=[x["event_id"] for x in best_sub])
    return _result(rule, "NOT_FIRED", metric=best_val, threshold=threshold, reason="below threshold")


def _eval_rapid(rule: dict, tx: list[dict], as_of: datetime) -> dict:
    win = timedelta(hours=rule["window_hours"])
    scan_from = as_of - timedelta(days=rule.get("scan_days", 90))
    ins = [x for x in tx if x["direction"] == "IN" and x["amount"] >= rule.get("min_amount", 0) and x["t"] >= scan_from]
    outs = [x for x in tx if x["direction"] == "OUT"]
    best, best_ids = 0.0, []
    for a in ins:
        got = [o for o in outs if a["t"] <= o["t"] <= a["t"] + win]
        ratio = sum(o["amount"] for o in got) / a["amount"] if a["amount"] else 0.0
        if ratio > best:
            best, best_ids = ratio, [a["event_id"]] + [o["event_id"] for o in got]
    if best >= rule["min_out_ratio"]:
        return _result(rule, "FIRED", score=rule["score"], metric=round(best, 2), threshold=rule["min_out_ratio"],
                       reason=f"{best:.0%} of an incoming amount left within {rule['window_hours']:g} h", txn_ids=best_ids)
    return _result(rule, "NOT_FIRED", metric=round(best, 2), threshold=rule["min_out_ratio"], reason="no rapid pass-through")


def _eval_dormant(rule: dict, tx: list[dict], as_of: datetime) -> dict:
    gap = timedelta(days=rule["gap_days"])
    if len(tx) < 2 or (tx[-1]["t"] - tx[0]["t"]) < gap:
        return _result(rule, "NOT_EVALUATED", reason="insufficient history: the customer's recorded history is shorter than the dormancy gap")
    for prev, cur in zip(tx, tx[1:]):
        if cur["t"] - prev["t"] >= gap and cur["amount"] >= rule.get("min_amount", 0) and cur["t"] >= as_of - timedelta(days=90):
            days = (cur["t"] - prev["t"]).days
            return _result(rule, "FIRED", score=rule["score"], metric=days, threshold=rule["gap_days"],
                           reason=f"first activity in {days} days, amount {cur['amount']:g}", txn_ids=[prev["event_id"], cur["event_id"]])
    return _result(rule, "NOT_FIRED", reason="no reactivation after a long gap")


def _eval_profile(rule: dict, tx: list[dict], as_of: datetime) -> dict:
    win = timedelta(days=rule["window_days"])
    base_from = as_of - timedelta(days=rule["baseline_days"])
    recent = [x for x in tx if x["t"] > as_of - win]
    base = [x for x in tx if base_from <= x["t"] <= as_of - win]
    span = (base[-1]["t"] - base[0]["t"]).days if len(base) > 1 else 0
    if span < rule.get("min_history_days", 60) or len(base) < rule.get("min_baseline_txns", 5):
        return _result(rule, "NOT_EVALUATED", reason="insufficient history to build the customer's own baseline")
    weeks = max((as_of - win - base_from).days / 7.0, 1.0)
    per_window = sum(x["amount"] for x in base) / weeks * (rule["window_days"] / 7.0)
    cur = sum(x["amount"] for x in recent)
    if per_window > 0 and cur >= rule["multiplier"] * per_window and cur >= rule.get("min_amount", 0):
        return _result(rule, "FIRED", score=rule["score"], metric=round(cur / per_window, 1), threshold=rule["multiplier"],
                       reason=f"recent total {cur:,.0f} is {cur / per_window:.1f}x the customer's own usual {per_window:,.0f}",
                       txn_ids=[x["event_id"] for x in recent])
    return _result(rule, "NOT_FIRED", metric=round(cur / per_window, 1) if per_window else 0, threshold=rule["multiplier"],
                   reason="consistent with the customer's own history")


_EVAL = {"aggregate": _eval_aggregate, "rapid_in_out": _eval_rapid, "dormant": _eval_dormant, "profile_deviation": _eval_profile}


# ------------------------------------------------------------------ evaluation of one customer

def band_for(score: int, bands: dict | None = None) -> str:
    b = {**DEFAULT_BANDS, **(bands or {})}
    return "HIGH" if score >= b["high"] else "REVIEW" if score >= b["review"] else "BELOW_ALERT"


def evaluate(txns: list[dict], rules: list[dict], base_currency: str = "EUR", as_of=None, bands: dict | None = None) -> dict:
    """Evaluate one customer's current transactions against rules (each rule dict may carry `_version`, `_mode`).

    ACTIVE rules add to the score; SHADOW rules are evaluated and reported but never change the score or raise an alert.
    """
    own = [x for x in txns if (x.get("currency") or base_currency) == base_currency]
    skipped = len(txns) - len(own)
    tx = _prep(own)
    when = parse_time(as_of) if as_of else (tx[-1]["t"] if tx else datetime.now(timezone.utc))
    tx = [x for x in tx if x["t"] <= when]
    results = []
    for r in rules:
        if r.get("_mode", "ACTIVE") not in ("ACTIVE", "SHADOW"):
            continue
        if not tx:
            res = _result(r, "NOT_EVALUATED", reason="no transactions")
        else:
            res = _EVAL[r["type"]](r, tx, when)
        res["mode"] = r.get("_mode", "ACTIVE")
        results.append(res)
    active_fired = [x for x in results if x["mode"] == "ACTIVE" and x["outcome"] == "FIRED"]
    score = max(0, min(100, sum(x["score"] for x in active_fired)))
    not_eval = [x["rule_key"] for x in results if x["mode"] == "ACTIVE" and x["outcome"] == "NOT_EVALUATED"]
    return {"as_of": iso(when), "transactions_used": len(tx), "score": score, "band": band_for(score, bands),
            "rules": results, "shadow_fired": [x["rule_key"] for x in results if x["mode"] == "SHADOW" and x["outcome"] == "FIRED"],
            "completeness": {"complete": not not_eval and not skipped, "not_evaluated": not_eval,
                             "excluded_other_currency": skipped,
                             "note": "A low score is not a clearance. Rules listed as not evaluated could not look at this customer."}}


# ------------------------------------------------------------------ cited narrative (template; never decides)

def narrate(result: dict, txns: list[dict]) -> dict:
    """A short summary in which every sentence cites transaction ids (T1, T2...). Abstains on what it cannot see."""
    order, cites = [], {}
    for r in result["rules"]:
        for e in r["txn_ids"]:
            if e not in cites:
                order.append(e)
                cites[e] = f"T{len(order)}"
    by = {x["event_id"]: x for x in txns}
    sent = []
    for r in result["rules"]:
        if r["outcome"] == "FIRED" and r["mode"] == "ACTIVE":
            c = [cites[e] for e in r["txn_ids"]][:8]
            sent.append({"text": f"{r['title']}: {r['reason']}.", "cites": c, "rule": r["rule_key"]})
    for r in result["rules"]:
        if r["outcome"] == "NOT_EVALUATED" and r["mode"] == "ACTIVE":
            sent.append({"text": f"{r['title']} could not be evaluated ({r['reason']}); this is not a clearance.", "cites": [], "rule": r["rule_key"]})
    if result["shadow_fired"]:
        sent.append({"text": "Shadow rules (not counted in the score) also fired: " + ", ".join(result["shadow_fired"]) + ".", "cites": [], "rule": None})
    if not any(s["cites"] for s in sent):
        sent.insert(0, {"text": "No active rule fired on the transactions received. This does not show the activity is normal.", "cites": [], "rule": None})
    table = [{"cite": c, "event_id": e, "direction": by[e]["direction"], "amount": by[e]["amount"], "currency": by[e].get("currency"),
              "booked_at": by[e]["booked_at"], "counterparty_country": by[e].get("counterparty_country")} for e, c in cites.items() if e in by]
    return {"engine": "tm-template-0.1.0", "decision": None, "sentences": sent, "transactions": table,
            "next_step": "A person reviews the cited transactions and decides. This summary never clears or reports anyone."}


def validate_narrative(n: dict) -> bool:
    known = {t["cite"] for t in n["transactions"]}
    return all(set(s["cites"]) <= known for s in n["sentences"]) and n["decision"] is None


# ------------------------------------------------------------------ starter catalogue (illustrative opening values)

def _r(key, title, family, type_, score, **p):
    return {"key": key, "title": title, "family": family, "type": type_, "score": score, **p}


STARTER_RULES = [
    _r("structuring_below_limit", "Several transfers just below a round limit", "structuring", "aggregate", 40, metric="count", window_days=14,
       filter={"amount_between": [9000, 9999.99]}, threshold=4),
    _r("round_amounts", "Repeated exact round amounts", "structuring", "aggregate", 20, metric="count", window_days=30,
       filter={"round_multiple": 1000, "amount_gte": 5000}, threshold=5),
    _r("velocity_burst", "Unusually many transactions in one day", "velocity", "aggregate", 25, metric="count", window_days=1, threshold=12),
    _r("large_single", "Single large transaction", "amount", "aggregate", 30, metric="count", window_days=1,
       filter={"amount_gte": 25000}, threshold=1),
    _r("outflow_30d", "High cumulative outflow in 30 days", "velocity", "aggregate", 30, metric="sum", direction="OUT", window_days=30, threshold=100000),
    _r("rapid_in_out_6h", "Funds leave within hours of arriving", "layering", "rapid_in_out", 60, window_hours=6, min_out_ratio=0.8, min_amount=5000),
    _r("rapid_in_out_48h", "Funds leave within two days of arriving", "layering", "rapid_in_out", 40, window_hours=48, min_out_ratio=0.8, min_amount=10000),
    _r("mule_fan_in", "Many different senders pay in within a week", "mule", "aggregate", 45, metric="distinct_count", field="counterparty",
       direction="IN", window_days=7, threshold=6),
    _r("fan_out_beneficiaries", "Many different beneficiaries paid in a day", "mule", "aggregate", 40, metric="distinct_count", field="counterparty",
       direction="OUT", window_days=1, threshold=8),
    _r("high_risk_country", "Counterparty in a high-risk country", "geography", "aggregate", 40, metric="count", window_days=30,
       filter={"countries_in": ["IR", "KP", "SY", "AF", "MM", "RU"]}, threshold=1,
       note="Illustrative list. Use the current EU/FATF lists in a real deployment."),
    _r("dormant_reactivation", "Dormant account suddenly active", "behaviour", "dormant", 35, gap_days=180, min_amount=5000),
    _r("profile_deviation", "Activity far above the customer's own usual level", "behaviour", "profile_deviation", 40,
       window_days=7, baseline_days=90, multiplier=5, min_amount=5000, min_history_days=45, min_baseline_txns=5),
]
