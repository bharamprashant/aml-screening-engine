"""Fraud Hunter: normalisation, link analysis, markers, privacy, tenant isolation and evaluation gates."""
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from nexus import fraud, fraud_demo
from nexus.api import create_app
from nexus.db import FraudApplication, FraudMarker
from nexus.fixtures import seed_demo, create_key
from nexus.db import Tenant

from datetime import datetime, timezone

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import eval_fraud  # noqa: E402

KEY = b"t"
NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)


def mk(ref, status="OPEN", **inp):
    n = fraud.normalise(inp)
    a = fraud.App(ref, NOW, fraud.hash_ids(KEY, n["ids"]), status, inp.get("country"))
    a.entity_type = inp.get("entity_type", "person")
    a.company_age_days = inp.get("company_age_days")
    return a, n


# ---------- normalisation ----------

def test_phone_formats_match():
    assert fraud.norm_phone("+46 70 123 45 67") == fraud.norm_phone("070-123 45 67") == fraud.norm_phone("0046701234567")
    assert fraud.norm_phone("123") is None


def test_email_aliases():
    assert fraud.norm_email("A.B+x@Gmail.com")[0] == "ab@gmail.com"
    assert fraud.norm_email("x@mailinator.com")[1] is True
    assert fraud.norm_email("not-an-email")[0] is None


def test_iban_checksum():
    assert fraud.norm_iban("GB82 WEST 1234 5698 7654 32")
    assert fraud.norm_iban("GB82 WEST 1234 5698 7654 33") is None


def test_address_ignores_unit_and_postcode_spacing():
    assert fraud.norm_address("Storgatan 5 lgh 1203, 411 05 Göteborg") == fraud.norm_address("storgatan 5, 41105 goteborg")


# ---------- link analysis ----------

def test_shared_iban_is_flagged_medium():
    book = fraud.Book()
    a, _ = mk("A", iban="GB82 WEST 1234 5698 7654 32", name="Aa Bb")
    book.add(a)
    b, n = mk("B", iban="GB82WEST12345698765432", name="Cc Dd")
    r = fraud.assess(book, b, flags=n["flags"], now=NOW)
    assert r["band"] == "MEDIUM" and r["reasons"][0]["code"] == "SHARED_IBAN"


def test_household_pattern_is_softened():
    book = fraud.Book()
    a, _ = mk("A", address="Parkgatan 9, 41105 Göteborg", name="Anna Berg")
    book.add(a)
    b, n = mk("B", address="Parkgatan 9, 41105 Göteborg", name="Erik Berg")
    r = fraud.assess(book, b, flags=n["flags"], now=NOW)
    assert r["band"] == "CLEAR"
    c, n = mk("C", address="Parkgatan 9, 41105 Göteborg", name="Erik Smith")
    assert fraud.assess(book, c, flags=n["flags"], now=NOW)["score"] > r["score"]


def test_common_address_is_damped_but_confirmed_fraud_overrides():
    book = fraud.Book()
    for i in range(15):
        a, _ = mk(f"A{i}", address="Box 1234, 41105 Göteborg", entity_type="organisation")
        book.add(a)
    x, n = mk("X", address="Box 1234, 41105 Göteborg")
    r = fraud.assess(book, x, flags=n["flags"], now=NOW)
    assert r["band"] == "CLEAR" and "address" in r["common_identifiers"]
    # an identifier used by confirmed fraud is never treated as common
    book2 = fraud.Book()
    for i in range(6):
        a, _ = mk(f"P{i}", status="CONFIRMED_FRAUD" if i == 0 else "OPEN", phone="+46 70 111 22 33")
        book2.add(a)
    y, n = mk("Y", phone="070 111 22 33")
    r2 = fraud.assess(book2, y, flags=n["flags"], now=NOW)
    assert r2["band"] in ("MEDIUM", "HIGH") and "CONNECTED_TO_CONFIRMED_FRAUD" in [x["code"] for x in r2["reasons"]]


def test_indirect_link_through_chain():
    book = fraud.Book()
    a, _ = mk("A", status="CONFIRMED_FRAUD", phone="+46 70 100 00 01")
    b, _ = mk("B", phone="+46 70 100 00 01", email="b@example.org")
    book.add(a); book.add(b)
    c, n = mk("C", email="b@example.org")
    codes = [x["code"] for x in fraud.assess(book, c, flags=n["flags"], now=NOW)["reasons"]]
    assert "LINKED_VIA_CONFIRMED_FRAUD" in codes


def test_risk_signals_and_limits_text():
    app, n = mk("Z", email="x@mailinator.com", country="KE", entity_type="organisation", company_age_days=30)
    r = fraud.assess(fraud.Book(), app, flags=n["flags"], now=NOW)
    assert {"DISPOSABLE_EMAIL", "HIGH_RISK_COUNTRY", "YOUNG_COMPANY"} <= {x["code"] for x in r["reasons"]}
    assert "first-time fraudster" in r["limits"]


# ---------- evaluation gates (synthetic, same author: a design check, not a benchmark) ----------

@pytest.mark.parametrize("seed", [7, 11, 23])
def test_eval_gates(seed):
    o = eval_fraud.run(seed)
    assert o["later_recall"] >= 0.75, o
    assert o["benign_fp"] <= 0.03, o


# ---------- API, privacy, isolation, markers ----------

@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.delenv("NEXUS_PUBLIC", raising=False)
    app = create_app(f"sqlite:///{tmp_path}/f.db")
    with app.state.Session.begin() as s:
        seed_demo(s, predictable_keys=True)
    return TestClient(app), app, tmp_path


def H(k):
    return {"X-API-Key": k}


def tenants(app):
    return ["nordbank", "lendr"]


def test_assessment_stores_no_raw_values(api):
    c, app, tmp = api
    t = tenants(app)[0]
    body = {"customer_ref": "R1", "phone": "+46 70 987 65 43", "email": "secret.person@example.org", "iban": "GB82 WEST 1234 5698 7654 32",
            "address": "Hemligagatan 7, 41105 Göteborg", "name": "Hemlig Person"}
    r = c.post("/v1/fraud/assessments", json=body, headers=H(f"demo-{t}-anna"))
    assert r.status_code == 201, r.text
    raw = open(f"{tmp}/f.db", "rb").read().lower()
    for needle in (b"secret.person", b"987 65 43", b"hemligagatan", b"hemlig person", b"gb82west"):
        assert needle not in raw


def test_tenants_are_isolated(api):
    c, app, _ = api
    t1, t2 = tenants(app)[:2]
    base = {"phone": "+46 70 222 33 44", "iban": "GB82 WEST 1234 5698 7654 32"}
    c.post("/v1/fraud/assessments", json={"customer_ref": "A", **base}, headers=H(f"demo-{t1}-anna"))
    r = c.post("/v1/fraud/assessments", json={"customer_ref": "B", **base}, headers=H(f"demo-{t2}-anna"))
    assert r.json()["band"] == "CLEAR" and r.json()["reasons"] == []


def test_marker_sharing_in_closed_group_and_dispute(api):
    c, app, _ = api
    t1, t2 = tenants(app)[:2]
    admin = H(f"demo-{t1}-admin")
    for t in (t1, t2):
        assert c.post(f"/v1/admin/fraud/groups/g1/members/{t}", headers=admin).status_code == 200
    body = {"customer_ref": "M1", "iban": "GB82 WEST 1234 5698 7654 32", "phone": "+46 70 333 44 55"}
    assert c.post("/v1/fraud/assessments", json=body, headers=H(f"demo-{t1}-anna")).status_code == 201
    out = c.post("/v1/fraud/applications/M1/outcome", json={"status": "CONFIRMED_FRAUD", "contribute_group": "g1", "reason": "MULE_ACCOUNT"},
                 headers=H(f"demo-{t1}-bilal"))
    assert out.json()["markers_added"] == 2
    # the other member sees a hit with a reason, but not who contributed it
    r = c.post("/v1/fraud/assessments", json={"customer_ref": "N1", "iban": "GB82 WEST 1234 5698 7654 32"}, headers=H(f"demo-{t2}-anna")).json()
    assert "MARKER_HIT" in [x["code"] for x in r["reasons"]]
    assert t1 not in str(r) and r["markers"][0]["reason"] == "MULE_ACCOUNT"
    # dispute stops it counting at once; only the contributor can resolve
    mid = r["markers"][0]["marker_id"]
    assert c.post(f"/v1/fraud/markers/{mid}/dispute", json={"note": "this is my customer's own account"}, headers=H(f"demo-{t2}-bilal")).status_code == 200
    r2 = c.post("/v1/fraud/assessments", json={"customer_ref": "N2", "iban": "GB82 WEST 1234 5698 7654 32"}, headers=H(f"demo-{t2}-anna")).json()
    assert "MARKER_HIT" not in [x["code"] for x in r2["reasons"]]
    assert c.post(f"/v1/fraud/markers/{mid}/resolve", json={"uphold": True}, headers=H(f"demo-{t2}-maja")).status_code == 404
    assert c.post(f"/v1/fraud/markers/{mid}/resolve", json={"uphold": False}, headers=H(f"demo-{t1}-maja")).status_code == 200


def test_contributing_requires_group_membership_and_role(api):
    c, app, _ = api
    t1 = tenants(app)[0]
    c.post("/v1/fraud/assessments", json={"customer_ref": "Q", "phone": "+46 70 444 55 66"}, headers=H(f"demo-{t1}-anna"))
    r = c.post("/v1/fraud/applications/Q/outcome", json={"status": "CONFIRMED_FRAUD", "contribute_group": "nogroup"}, headers=H(f"demo-{t1}-bilal"))
    assert r.status_code == 403
    r = c.post("/v1/fraud/applications/Q/outcome", json={"status": "CONFIRMED_FRAUD"}, headers=H(f"demo-{t1}-anna"))
    assert r.status_code == 403
    assert c.post("/v1/fraud/assessments", json={"customer_ref": "Q"}).status_code == 401


def test_hostile_input_is_handled(api):
    c, app, _ = api
    t = tenants(app)[0]
    body = {"customer_ref": "H1", "phone": "9" * 500, "email": "@@@", "address": "x" * 299, "iban": "'; DROP TABLE x;--",
            "directors": [{"name": "A B"}] * 20}
    r = c.post("/v1/fraud/assessments", json=body, headers=H(f"demo-{t}-anna"))
    assert r.status_code in (201, 422)


# ---------- public demo ----------

@pytest.fixture
def pub(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_PUBLIC", "1")
    monkeypatch.setenv("NEXUS_PUBLIC_SOURCES", "SYN-UN,SYN-EU")
    app = create_app(f"sqlite:///{tmp_path}/p.db")
    return TestClient(app), app


def test_demo_presets_behave(pub):
    pr = fraud_demo.presets()
    for key, want in (("mule", "HIGH"), ("farm", "HIGH"), ("synthetic", "HIGH"), ("family", "CLEAR"), ("agent", "CLEAR"), ("clean", "CLEAR")):
        r = fraud_demo.assess_demo({k: v for k, v in pr[key].items() if k != "label"})
        assert r["band"] == want, (key, r["score"], r["band"])


def test_demo_page_and_sandbox_store_nothing(pub):
    c, app = pub
    assert c.get("/fraud-demo?preset=mule").status_code == 200
    r = c.post("/v1/sandbox/fraud", json={"iban": "GB82 WEST 1234 5698 7654 32", "phone": "+46 70 999 88 77"})
    assert r.status_code == 200 and r.json()["stored"] is False
    with app.state.Session() as s:
        assert s.scalar(select(FraudApplication.id).limit(1)) is None
    assert c.post("/fraud-demo", data={"phone": "070 111 22 33", "country": "KE"}).status_code == 200
