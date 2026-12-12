"""Nexus Monitor: ingestion integrity, rules and governance, evaluation, replay, cases, batch screening."""
from datetime import datetime, timedelta, timezone

from nexus import tm, tm_synth

from .conftest import H

ANNA, BILAL, MAJA, OLOF = (f"demo-nordbank-{u}" for u in ("anna", "bilal", "maja", "olof"))
T0 = datetime(2026, 11, 20, 9, 0, tzinfo=timezone.utc)


def tx(n, direction="OUT", amount=100.0, hours=0, ref="C1", cp="ACC-X", country="SE", **kw):
    return {"event_id": f"E{n}", "customer_ref": ref, "direction": direction, "amount": amount, "currency": "EUR",
            "booked_at": tm.iso(T0 + timedelta(hours=hours)), "counterparty": cp, "counterparty_country": country, **kw}


def post_batch(api, events, key=ANNA):
    r = api.post("/v1/tm/transactions/batch", json={"events": events}, headers=H(key))
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------- engine (pure)

def test_starter_rules_are_valid_and_unknown_fields_rejected():
    assert all(not tm.validate_rule(r) for r in tm.STARTER_RULES)
    bad = {**tm.STARTER_RULES[0], "run_this": "import os"}
    assert any("unknown field" in e for e in tm.validate_rule(bad))
    assert tm.validate_rule({**tm.STARTER_RULES[0], "score": 500})


def test_rapid_in_out_fires_and_cites_transactions():
    rows = [tx(1, "IN", 20000, 0), tx(2, "OUT", 17000, 2), tx(3, "OUT", 1500, 3)]
    rules = [{**r, "_version": 1, "_mode": "ACTIVE"} for r in tm.STARTER_RULES]
    res = tm.evaluate(rows, rules)
    fired = {r["rule_key"]: r for r in res["rules"] if r["outcome"] == "FIRED"}
    assert "rapid_in_out_6h" in fired and set(fired["rapid_in_out_6h"]["txn_ids"]) == {"E1", "E2", "E3"}
    n = tm.narrate(res, rows)
    assert tm.validate_narrative(n) and n["decision"] is None
    assert any(s["cites"] for s in n["sentences"])


def test_not_evaluated_is_never_a_clearance():
    rows = [tx(1, "IN", 100, 0), tx(2, "OUT", 50, 5)]
    res = tm.evaluate(rows, [{**r, "_mode": "ACTIVE"} for r in tm.STARTER_RULES])
    assert res["band"] == "BELOW_ALERT" and not res["completeness"]["complete"]
    assert "dormant_reactivation" in res["completeness"]["not_evaluated"]
    assert "not a clearance" in res["completeness"]["note"]
    n = tm.narrate(res, rows)
    assert any("not a clearance" in s["text"] for s in n["sentences"])


def test_shadow_rule_reports_but_does_not_score():
    rule = {**tm.STARTER_RULES[3], "_mode": "SHADOW"}          # large_single
    res = tm.evaluate([tx(1, "OUT", 30000, 0)], [rule])
    assert res["score"] == 0 and res["shadow_fired"] == ["large_single"]


def test_other_currency_is_excluded_and_reported():
    rows = [tx(1, "OUT", 30000, 0), {**tx(2, "OUT", 30000, 1), "currency": "SEK"}]
    res = tm.evaluate(rows, [{**tm.STARTER_RULES[3], "_mode": "ACTIVE"}])
    assert res["completeness"]["excluded_other_currency"] == 1 and not res["completeness"]["complete"]


def test_synthetic_backtest_is_deterministic_and_has_lookalikes():
    a, b = tm_synth.generate(7, 300), tm_synth.generate(7, 300)
    assert a["customers"] == b["customers"]
    rules = [{**r, "_mode": "ACTIVE"} for r in tm.STARTER_RULES]
    bt = tm_synth.backtest(a, rules)
    assert bt["overall"]["recall"] >= 0.8                      # own synthetic labels: an own test, not real accuracy
    assert bt["overall"]["false_positives"] > 0                # innocent look-alikes do alert; that is the tuning story
    assert sum(v["alerted"] for v in bt["lookalikes"].values()) > 0
    pts = tm_synth.sweep(a, tm.STARTER_RULES[7], "threshold", [3, 6, 12])
    assert pts[0]["flagged"] > pts[-1]["flagged"]              # raising the line lowers alerts


# ---------------------------------------------------------------- ingestion integrity

def test_ingest_is_idempotent_and_reconciles(api):
    ev = [tx(1, hours=0), tx(2, hours=1), {**tx(3), "amount": -5}, {**tx(4), "currency": "euro"}]
    r = post_batch(api, ev)
    assert r["reconciliation"] == {"received": 4, "accepted": 2, "duplicate": 0, "conflict": 0, "rejected": 2} and r["balanced"]
    again = post_batch(api, ev[:2])
    assert again["reconciliation"]["duplicate"] == 2 and again["reconciliation"]["accepted"] == 0
    clash = post_batch(api, [{**tx(1, hours=0), "amount": 999.0}])
    assert clash["items"][0]["status"] == "CONFLICT"
    rep = api.get("/v1/tm/ingestions", headers=H(ANNA)).json()
    assert rep["stock"]["events"] == 2 and len(rep["ingestions"]) == 3


def test_correction_and_reversal_keep_the_original(api):
    post_batch(api, [tx(1, "OUT", 100, 0)])
    r = api.post("/v1/tm/transactions/E1/corrections", headers=H(ANNA),
                 json={"reason": "amount keyed wrong", "transaction": {**tx(1, "OUT", 250, 0)}})
    assert r.status_code == 200 and r.json()["revision"] == 2
    assert api.post("/v1/tm/transactions/E1/reversal", headers=H(ANNA), json={"reason": "payment returned"}).json()["status"] == "REVERSED"
    assert api.post("/v1/tm/transactions/E1/reversal", headers=H(ANNA), json={"reason": "payment returned"}).status_code == 409
    stock = api.get("/v1/tm/ingestions", headers=H(ANNA)).json()["stock"]
    assert stock["revisions"] == 3 and stock["corrected"] == 1 and stock["reversed"] == 1 and stock["current_transactions"] == 0


def test_late_events_are_flagged_and_properties_are_typed(api):
    post_batch(api, [tx(1, hours=10)])
    r = post_batch(api, [{**tx(2, hours=1), "properties": [{"name": "k", "type": "Number", "value": "not a number"}]}, tx(3, hours=2)])
    assert r["reconciliation"]["rejected"] == 1
    assert next(i for i in r["items"] if i["event_id"] == "E3")["late"] is True


def test_counterparty_is_never_stored_in_clear(api, db):
    from sqlalchemy import select
    from nexus.db import TmTransaction
    post_batch(api, [tx(1, cp="SE5550000000054910000003")])
    with api.app.state.Session() as s:
        row = s.scalars(select(TmTransaction)).first()
        assert "5491" not in (row.counterparty_idx or "") and row.counterparty_masked.endswith("0003") and "SE55500" not in row.counterparty_masked


def test_tenant_isolation_and_roles(api):
    post_batch(api, [tx(1)])
    other = "demo-lendr-anna"
    assert api.get("/v1/tm/ingestions", headers=H(other)).json()["stock"]["events"] == 0
    assert api.post("/v1/tm/transactions/batch", json={"events": [tx(9)]}, headers=H(OLOF)).status_code == 403   # auditor reads only
    assert api.post("/v1/tm/transactions/batch", json={"events": [tx(9)]}).status_code == 401


# ---------------------------------------------------------------- rule governance

RULE = {"key": "big_in", "title": "Big incoming", "family": "amount", "type": "aggregate", "score": 45, "metric": "count",
        "window_days": 1, "direction": "IN", "filter": {"amount_gte": 5000}, "threshold": 1}


def test_rule_lifecycle_four_eyes_shadow_and_rollback(api):
    v = api.post("/v1/tm/rules", json=RULE, headers=H(ANNA)).json()
    assert v["mode"] == "DRAFT" and v["version"] == 1
    assert api.post("/v1/tm/rules/big_in/versions/1/transition", json={"to": "ACTIVE", "reason": "go live now please ok"}, headers=H(BILAL)).status_code == 409
    assert api.post("/v1/tm/rules/big_in/versions/1/transition", json={"to": "SHADOW", "reason": "try"}, headers=H(ANNA)).json()["mode"] == "SHADOW"
    assert api.post("/v1/tm/rules/big_in/versions/1/transition", json={"to": "ACTIVE", "reason": "approved after shadow run"}, headers=H(ANNA)).status_code in (403, 409)
    post_batch(api, [tx(1, "IN", 9000, 0)])
    ok = api.post("/v1/tm/rules/big_in/versions/1/transition", json={"to": "ACTIVE", "reason": "shadow run looked right, approved"}, headers=H(BILAL))
    assert ok.status_code == 200 and ok.json()["approved_by"] == "bilal"
    assert ok.json()["history"][-1]["fired_on_customers_at_activation"] == 1
    v2 = api.post("/v1/tm/rules", json={**RULE, "threshold": 2}, headers=H(ANNA)).json()
    assert v2["version"] == 2
    api.post("/v1/tm/rules/big_in/versions/2/transition", json={"to": "SHADOW", "reason": "x"}, headers=H(ANNA))
    api.post("/v1/tm/rules/big_in/versions/2/transition", json={"to": "ACTIVE", "reason": "tighter line approved by reviewer"}, headers=H(BILAL))
    modes = {(r["rule_key"], r["version"]): r["mode"] for r in api.get("/v1/tm/rules", headers=H(ANNA)).json()}
    assert modes[("big_in", 1)] == "RETIRED" and modes[("big_in", 2)] == "ACTIVE"
    assert api.post("/v1/tm/rules/big_in/versions/1/transition", json={"to": "ACTIVE", "reason": "rolling back, v2 too tight"}, headers=H(BILAL)).status_code == 403
    rb = api.post("/v1/tm/rules/big_in/versions/1/transition", json={"to": "ACTIVE", "reason": "rolling back, v2 too tight"}, headers=H(MAJA))
    assert rb.status_code == 200 and rb.json()["history"][-1]["rollback"] is True
    audit = api.get("/v1/audit", headers=H(MAJA)).json()
    assert audit["chain_ok"] and any(e["event"] == "tm_rule_transition" for e in audit["events"])


def test_invalid_rule_is_rejected(api):
    r = api.post("/v1/tm/rules", json={**RULE, "metric": "median"}, headers=H(ANNA))
    assert r.status_code == 422 and "metric" in r.text


# ---------------------------------------------------------------- evaluation, replay, cases

def structuring_events(ref="C7"):
    return [tx(i, "OUT", 9500 + i * 10, hours=i * 12, ref=ref, cp=f"ACC-{i}") for i in range(1, 7)]


def test_evaluate_raises_one_case_replay_is_identical_and_four_eyes_close(api):
    post_batch(api, structuring_events())
    run = api.post("/v1/tm/customers/C7/evaluate", headers=H(ANNA)).json()
    assert run["band"] in ("REVIEW", "HIGH") and run["case_id"] and run["completeness"]["note"]
    assert any(r["rule_key"] == "structuring_below_limit" and r["outcome"] == "FIRED" for r in run["rules"])
    assert run["context"]["screening"] is None and "not added" in run["context"]["note"]
    run2 = api.post("/v1/tm/customers/C7/evaluate", headers=H(ANNA)).json()
    assert run2["case_id"] == run["case_id"]                                      # one case per customer
    rp = api.post(f"/v1/tm/runs/{run['run_id']}/replay", headers=H(OLOF)).json()
    assert rp["identical"] is True and rp["inputs"] == 6
    cid = run["case_id"]
    why = "T1 to T6 are repeated transfers to new accounts just under 10,000."
    assert api.post(f"/v1/tm/cases/{cid}/decisions", json={"action": "NO_SUSPICION", "reason": why}, headers=H(ANNA)).json()["status"] == "PENDING_SECOND_REVIEW"
    assert api.post(f"/v1/tm/cases/{cid}/decisions", json={"action": "NO_SUSPICION", "reason": why}, headers=H(ANNA)).status_code == 409
    assert api.post(f"/v1/tm/cases/{cid}/decisions", json={"action": "NO_SUSPICION", "reason": why}, headers=H(OLOF)).status_code == 403
    assert api.post(f"/v1/tm/cases/{cid}/decisions", json={"action": "NO_SUSPICION", "reason": why + " Checked."}, headers=H(BILAL)).json()["status"] == "CLOSED"
    assert api.get(f"/v1/tm/cases/{cid}", headers=H(ANNA)).json()["runs"][0]["narrative"]["decision"] is None


def test_reversal_changes_the_next_evaluation_but_not_the_replay(api):
    post_batch(api, structuring_events("C8"))
    before = api.post("/v1/tm/customers/C8/evaluate", headers=H(ANNA)).json()
    for i in range(1, 7):
        api.post(f"/v1/tm/transactions/E{i}/reversal", headers=H(ANNA), json={"reason": "all returned by bank"})
    assert api.post("/v1/tm/customers/C8/evaluate", headers=H(ANNA)).status_code == 404       # nothing left to evaluate
    assert api.post(f"/v1/tm/runs/{before['run_id']}/replay", headers=H(ANNA)).json()["identical"] is True


def test_context_from_screening_is_shown_not_scored(api):
    api.post("/v1/screenings", json={"customer_ref": "C9", "name": "Samir Example", "dob": "1979-05-12", "nationality": "SY"}, headers=H(ANNA))
    post_batch(api, [tx(1, "OUT", 100, 0, ref="C9")])
    run = api.post("/v1/tm/customers/C9/evaluate", headers=H(ANNA)).json()
    assert run["context"]["screening"]["outcome"] and run["score"] == 0


def test_backtest_candidate_shows_operating_points(api):
    r = api.post("/v1/tm/rules/backtest", headers=H(ANNA), json={"rule": RULE, "sweep": {"param": "threshold", "values": [1, 2, 3]}})
    assert r.status_code == 200, r.text
    j = r.json()
    assert "own test" in j["source"] and len(j["operating_points"]) == 3 and "overall_with_candidate" in j
    bad = api.post("/v1/tm/rules/backtest", headers=H(ANNA), json={"rule": RULE, "sweep": {"param": "key", "values": [1]}})
    assert bad.status_code == 422


# ---------------------------------------------------------------- public demo and batch screening

def test_public_monitor_demo(api):
    r = api.post("/v1/sandbox/monitor", json={"preset": "rapid_in_out"}).json()
    assert r["band"] != "BELOW_ALERT" and r["narrative"]["decision"] is None and r["synthetic"]
    ok = api.post("/v1/sandbox/monitor", json={"preset": "payroll_company"}).json()
    assert ok["label_for_demo"]["lookalike"] == "payroll_company"
    assert api.post("/v1/sandbox/monitor", json={"preset": "nope"}).status_code == 404
    s = api.get("/v1/sandbox/monitor/summary").json()
    assert s["overall"]["recall"] >= 0.8 and s["operating_points"]["rows"] and "own tests" in s["note"].lower()
    page = api.get("/monitor?preset=rapid_in_out")
    assert page.status_code == 200 and "Synthetic" in page.text and "T1" in page.text and "not a clearance" in page.text.lower()
    assert api.get("/monitor?preset=nope").status_code == 200


def test_batch_screening_reconciles_and_replays(api):
    items = [{"customer_ref": "B1", "name": "Samir Example", "dob": "1979-05-12", "nationality": "SY"},
             {"customer_ref": "B2", "name": "Anna Lindqvist"}, {"customer_ref": "", "name": "x"}, {"name": "no ref"}]
    r = api.post("/v1/screenings/batch", json={"items": items}, headers={**H(ANNA), "Idempotency-Key": "bk1"}).json()
    c = r["reconciliation"]
    assert c["received"] == 4 and c["screened"] == 2 and c["rejected"] == 2 and r["balanced"] and r["engine_version"] and r["policy_version"]
    assert sum(r["outcomes"].values()) == 2
    again = api.post("/v1/screenings/batch", json={"items": items}, headers={**H(ANNA), "Idempotency-Key": "bk1"}).json()
    assert again["reconciliation"]["replayed"] == 2 and again["reconciliation"]["screened"] == 0
    assert {i["screening_id"] for i in r["items"] if "screening_id" in i} == {i["screening_id"] for i in again["items"] if "screening_id" in i}
    assert api.post("/v1/screenings/batch", json={"items": items}, headers=H(OLOF)).status_code == 403
