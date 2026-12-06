"""Stateless public demo of Fraud Hunter on a fictional book of applications. Nothing the visitor types is stored."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from functools import lru_cache

from . import fraud, fraud_synth

KEY = b"public-demo-key-not-secret"
FIELDS = ("name", "phone", "email", "address", "iban", "device_id", "ip", "company_no", "country", "company_age_days", "entity_type")


@lru_cache(maxsize=1)
def _state():
    apps = fraud_synth.Gen(7).build(150, 8)
    book = fraud.Book()
    t0 = datetime(2026, 11, 1, tzinfo=timezone.utc)
    by_ref = {}
    for i, a in enumerate(apps):
        n = fraud.normalise(a.inp)
        ts = t0 + timedelta(minutes=30 * i)
        app = fraud.App(a.ref, ts, fraud.hash_ids(KEY, n["ids"]), "OPEN", a.inp.get("country"), a.inp.get("company_age_days"),
                        a.inp.get("entity_type", "person"))
        r = fraud.assess(book, app, flags=n["flags"], now=ts)
        flagged = r["band"] in ("MEDIUM", "HIGH")
        app.status = ("CONFIRMED_FRAUD" if a.label == "fraud" else "CLEARED") if flagged else "OPEN"
        book.add(app)
        by_ref[a.ref] = a
    markers = set()
    for a in apps:        # a small shared marker list: the first device of ring 0's members and a phone from a mule ring
        if a.label == "fraud" and a.index_in_group == 0:
            markers.add(("device", fraud.hid(fraud.group_key("demo"), "device", a.inp["device_id"].lower())))
    return apps, book, markers, by_ref


def presets() -> dict[str, dict]:
    apps, _, _, _ = _state()
    first = {}
    for a in apps:
        if a.label == "fraud" and a.index_in_group == 1 and a.tags[0] not in first:
            first[a.tags[0]] = a
    fam = next(a for a in apps if a.tags == ["family"] and a.index_in_group == 1)
    agent = next(a for a in apps if "registered_agent" in a.tags)
    fresh = fraud_synth.Gen(99).person()
    mule = {k: v for k, v in first["mule"].inp.items() if k in ("iban",)}
    return {
        "mule": {"label": "Re-uses a bank account seen on other applications", **{k: first["mule"].inp[k] for k in ("name", "iban", "country")},
                 "phone": "+46 70 555 01 99", "email": "new.person@example.org", "address": "Nytorget 3, 41105 Göteborg"},
        "farm": {"label": "Same device as a group of other applicants", **{k: first["farm"].inp[k] for k in ("name", "device_id", "country")},
                 "iban": "", "email": "farm.new@example.org"},
        "synthetic": {"label": "Phone and address shared with other applicants", **{k: first["synthetic"].inp[k] for k in ("name", "phone", "address", "country")}},
        "family": {"label": "Family at the same address, same surname", **{k: fam.inp[k] for k in ("name", "address", "country")}},
        "agent": {"label": "Company at a busy registered-agent address", "name": "Nova Holding", "address": agent.inp["address"],
                  "entity_type": "organisation", "company_no": "5590123456", "company_age_days": "900", "country": "SE"},
        "risky": {"label": "Disposable email, young company, high-risk country", "name": "Zeta Trading", "email": "tmp123@mailinator.com",
                  "entity_type": "organisation", "company_no": "5599999999", "company_age_days": "40", "country": "KE"},
        "clean": {"label": "Clean new applicant", **{k: fresh[k] for k in ("name", "phone", "email", "address", "iban", "device_id", "country")}},
    }


def assess_demo(inp: dict) -> dict:
    _, book, markers, _ = _state()
    n = fraud.normalise(inp)
    ids = fraud.hash_ids(KEY, n["ids"])
    now = datetime.now(timezone.utc)
    age = inp.get("company_age_days")
    app = fraud.App("you", now, ids, "OPEN", (inp.get("country") or "").upper() or None,
                    int(age) if str(age or "").isdigit() else None, inp.get("entity_type") or "person")
    gk = fraud.group_key("demo")
    hits = [{"kind": k, "reason": "CONFIRMED_FRAUD"} for k, vals in n["ids"].items() if k in ("phone", "email", "iban", "device", "company", "director")
            for v in vals if (k, fraud.hid(gk, k, v)) in markers]
    r = fraud.assess(book, app, flags=n["flags"], marker_hits=hits, now=now)
    r["input_notes"] = n["notes"]
    r["stored"] = False
    return r
