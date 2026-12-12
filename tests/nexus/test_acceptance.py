"""Mandatory acceptance tests (docs/MASTER_PROMPT.md §10), M1 scope.

Each test name maps to a row in docs/compliance/traceability.csv.
"""

import logging

from sqlalchemy import select, text

from nexus import sources
from nexus.db import Customer, Screening, SnapshotRow
from nexus.fixtures import eu_v2_delisting, eu_v2_truncated

from .conftest import H, SAMIR_OTHER, SAMIR_VERIFIED

ANNA, BILAL, MAJA, OLOF, ADMIN = (f"demo-nordbank-{u}" for u in ("anna", "bilal", "maja", "olof", "admin"))


def screen(api, body, key=ANNA, **headers):
    r = api.post("/v1/screenings", json=body, headers={**H(key), **headers})
    assert r.status_code == 201, r.text
    return r.json()


def cand(res, entity="SYN:samir-example"):
    return next(c for c in res["candidates"] if c["entity_ref"] == entity)


# AT-01
def test_identical_name_with_no_other_data_stays_unresolved(api):
    res = screen(api, {"customer_ref": "X1", "name": "Samir Example"})
    c = cand(res)
    assert c["state"] == "INSUFFICIENT_INFORMATION"
    assert res["outcome"] == "ALERT"          # a human must look; never auto-cleared, never auto-confirmed


# AT-02
def test_typo_still_retrieves_the_right_candidate(api):
    res = screen(api, {"customer_ref": "X2", "name": "Sameer Exampel"})
    assert cand(res)["entity_ref"] == "SYN:samir-example"


# AT-03
def test_same_name_with_verified_contradicting_identity_is_not_confirmed(api):
    c = cand(screen(api, SAMIR_OTHER))
    assert c["state"] == "LIKELY_DIFFERENT_PERSON"
    assert c["alertable"] is True             # nordbank policy: still goes to a human
    assert any(f["agreement"] == "CONTRADICT" and f["attribute"] == "dob" for f in c["evidence"])


# AT-04
def test_verified_multi_field_agreement_reaches_strong_pending_review(api):
    c = cand(screen(api, SAMIR_VERIFIED))
    assert c["state"] == "STRONG_MATCH_PENDING_REVIEW"


# AT-05
def test_no_match_only_when_all_required_checks_completed(api):
    res = screen(api, {"customer_ref": "X5", "name": "Anna Andersson", "dob": "1990-01-01"})
    assert res["job_health"] == "COMPLETE" and res["outcome"] == "NO_MATCH_FOUND"
    api.post("/v1/admin/sources/MOCK-PEP/availability", json={"available": False}, headers=H(ADMIN))
    res = screen(api, {"customer_ref": "X5b", "name": "Anna Andersson", "dob": "1990-01-01"})
    assert res["outcome"] == "SCREENING_INCOMPLETE"


# AT-06
def test_provider_outage_returns_incomplete_never_clear(api):
    api.post("/v1/admin/sources/MOCK-PEP/availability", json={"available": False, "note": "demo outage"}, headers=H(ADMIN))
    res = screen(api, SAMIR_VERIFIED)
    assert res["job_health"] == "SCREENING_INCOMPLETE" and res["outcome"] == "SCREENING_INCOMPLETE"
    pep = next(s for s in res["sources"] if s["authority"] == "MOCK-PEP")
    assert pep["status"] == "SOURCE_UNAVAILABLE"
    assert cand(res)["state"] == "STRONG_MATCH_PENDING_REVIEW"   # usable sources still show the hit


def test_stale_snapshot_source_returns_data_stale(db):
    from datetime import timedelta
    from nexus.db import SourceHealthRow, Tenant, utcnow
    from nexus import screening
    from nexus.domain import ScreeningRequestIn
    with db.begin() as s:
        s.get(SourceHealthRow, "SYN-EU").last_success_at = utcnow() - timedelta(hours=100)
        t = s.get(Tenant, "nordbank")
        c = screening.upsert_customer(s, t, ScreeningRequestIn(customer_ref="S1", name="Anna Andersson"))
        r = screening.run(s, t, c, trigger="t", actor="t")
        assert r.outcome == "SCREENING_INCOMPLETE"
        assert next(v for v in r.result["sources"] if v["authority"] == "SYN-EU")["status"] == "DATA_STALE"


def test_feed_down_but_fresh_uses_last_known_good(db):
    from nexus.db import Tenant
    from nexus import screening
    from nexus.domain import ScreeningRequestIn
    with db.begin() as s:
        sources.set_availability(s, "SYN-EU", False, "t", "simulated")
        t = s.get(Tenant, "nordbank")
        c = screening.upsert_customer(s, t, ScreeningRequestIn(customer_ref="S2", name="Anna Andersson"))
        r = screening.run(s, t, c, trigger="t", actor="t")
        assert r.job_health == "COMPLETE"
        assert next(v for v in r.result["sources"] if v["authority"] == "SYN-EU")["status"] == "OK_LAST_KNOWN_GOOD"


# AT-07
def test_failed_or_truncated_download_cannot_mass_delist(api, db):
    with db.begin() as s:
        res = sources.ingest(s, eu_v2_truncated(), actor="t")
        assert res["status"] == "QUARANTINED" and res["delisted"] == []
        current = sources.latest_published(s, "SYN-EU")
        assert current.version == "SYN-2026-11-01"           # previous snapshot still current
        assert all(r.status.value == "ACTIVE" for r in sources.records_of(current))


# AT-08 / AT-09
def test_verified_delisting_changes_only_that_authority_and_opens_review(api):
    first = screen(api, SAMIR_VERIFIED)
    r = api.post("/v1/admin/snapshots", json=eu_v2_delisting().model_dump(mode="json"), headers=H(ADMIN))
    body = r.json()
    assert body["status"] == "PUBLISHED" and body["delisted"] == ["SYN:samir-example"]
    # The customer's case is still open, so the change is added to it as a note (no duplicate task).
    open_case = api.get(f"/v1/cases/{first['case_id']}", headers=H(ANNA)).json()
    assert "SYN-EU changed the designation" in open_case["note"] and "SYN-UN: ACTIVE" in open_case["note"]
    assert open_case["status"] == "OPEN"                    # nothing closed or released automatically
    again = screen(api, {**SAMIR_VERIFIED})
    des = {d["authority"]: d for d in cand(again)["designations"]}
    assert des["SYN-EU"]["status"] == "DELISTED" and des["SYN-EU"]["applicable"] is False
    assert des["SYN-UN"]["status"] == "ACTIVE" and des["SYN-UN"]["applicable"] is True   # other authority stays visible


# AT-10
def test_historical_replay_uses_original_policy_and_source_versions(api):
    first = screen(api, SAMIR_VERIFIED)
    api.post("/v1/admin/snapshots", json=eu_v2_delisting().model_dump(mode="json"), headers=H(ADMIN))
    rep = api.post(f"/v1/screenings/{first['screening_id']}/replay", headers=H(ANNA)).json()
    assert rep["identical"] is True
    orig = api.get(f"/v1/screenings/{first['screening_id']}", headers=H(ANNA)).json()
    assert {d["authority"]: d["status"] for d in cand(orig)["designations"]}["SYN-EU"] == "ACTIVE"


# AT-11
def test_no_cross_tenant_access(api):
    res = screen(api, SAMIR_VERIFIED)
    other = H("demo-lendr-anna")
    assert api.get(f"/v1/screenings/{res['screening_id']}", headers=other).status_code == 404
    assert api.get(f"/v1/cases/{res['case_id']}", headers=other).status_code == 404
    assert api.post(f"/v1/cases/{res['case_id']}/decisions", headers=other,
                    json={"entity_ref": "SYN:samir-example", "action": "FALSE_POSITIVE", "reason": "x" * 20}).status_code == 404
    assert api.post(f"/v1/screenings/{res['screening_id']}/replay", headers=other).status_code == 404
    assert res["case_id"] not in [c["case_id"] for c in api.get("/v1/cases", headers=other).json()]


# AT-12
def test_restricted_identifiers_not_in_logs_or_database(api, caplog, tmp_path):
    caplog.set_level(logging.DEBUG)
    screen(api, SAMIR_VERIFIED)
    assert "N0012345" not in caplog.text
    raw = (tmp_path / "api.db").read_bytes()
    # The listed passport is public reference data and may appear in snapshots; the CUSTOMER table must not hold it.
    with api.app.state.Session() as s:
        cust = s.scalars(select(Customer)).first()
        assert "N0012345" not in str(cust.identifiers)
        assert cust.identifiers[0]["masked"].endswith("2345")
        rows = s.execute(text("select result from screenings")).all()
        assert all("N0012345" not in str(r) for r in rows)
    assert raw  # db exists


# AT-14
def test_reviewer_cannot_approve_own_decision_under_dual_control(api):
    res = screen(api, SAMIR_VERIFIED)
    cid, ent = res["case_id"], "SYN:samir-example"
    url = f"/v1/cases/{cid}/decisions"
    ok = {"entity_ref": ent, "action": "CONFIRMED_MATCH", "reason": "Passport and DOB match the UN record"}
    assert api.post(url, json=ok, headers=H(ANNA)).json()["status"] == "PENDING_SECOND_REVIEW"
    r = api.post(url, json=ok, headers=H(ANNA))
    assert r.status_code == 409 and "already decided" in r.json()["detail"]
    r = api.post(url, json=ok, headers=H("demo-nordbank-anna"))
    assert r.status_code == 409
    assert api.post(url, json={**ok, "reason": "short"}, headers=H(BILAL)).status_code == 409
    assert api.post(url, json=ok, headers=H(OLOF)).status_code == 409          # auditor cannot decide
    assert api.post(url, json=ok, headers=H(BILAL)).json()["status"] == "CLOSED"


def test_four_eyes_disagreement_escalates(api):
    res = screen(api, SAMIR_VERIFIED)
    url = f"/v1/cases/{res['case_id']}/decisions"
    api.post(url, json={"entity_ref": "SYN:samir-example", "action": "FALSE_POSITIVE", "reason": "I think the DOB differs here"}, headers=H(ANNA))
    r = api.post(url, json={"entity_ref": "SYN:samir-example", "action": "CONFIRMED_MATCH", "reason": "Passport matches the listing exactly"}, headers=H(BILAL))
    assert r.json()["status"] == "ESCALATED"


# AT-15 (screening analogue of "duplicate transaction creates no duplicate alert")
def test_idempotent_request_and_repeat_screen_create_no_duplicate_case(api):
    a = screen(api, SAMIR_VERIFIED, **{"Idempotency-Key": "k-1"})
    b = screen(api, SAMIR_VERIFIED, **{"Idempotency-Key": "k-1"})
    assert a["screening_id"] == b["screening_id"]
    c = screen(api, SAMIR_VERIFIED)
    assert c["case_id"] == a["case_id"]                     # same customer, same entity: case reused
    assert len(api.get("/v1/cases", headers=H(ANNA)).json()) == 1


# Suppression is scoped and lapses on change (master prompt §7.6)
def test_false_positive_suppression_is_scoped_and_invalidated_on_change(api):
    res = screen(api, SAMIR_OTHER)
    url = f"/v1/cases/{res['case_id']}/decisions"
    api.post(url, json={"entity_ref": "SYN:samir-example", "action": "FALSE_POSITIVE",
                        "reason": "Verified DOB 1994 vs listed 1979; Swedish national"}, headers=H(ANNA))
    again = screen(api, SAMIR_OTHER)
    assert again["outcome"] == "NO_MATCH_FOUND" and cand(again)["suppressed_by"]
    changed = screen(api, {**SAMIR_OTHER, "nationality": "SY"})
    assert changed["outcome"] == "ALERT" and cand(changed)["suppressed_by"] is None
    other_customer = screen(api, {**SAMIR_OTHER, "customer_ref": "C9"})
    assert other_customer["outcome"] == "ALERT"             # never a name-level whitelist


# Policy auto-discount needs VERIFIED contradicting evidence (lendr tenant)
def test_auto_discount_only_on_verified_contradiction(api):
    lendr = "demo-lendr-anna"
    res = screen(api, SAMIR_OTHER, key=lendr)
    c = cand(res)
    assert c["auto_decision"] == "FALSE_POSITIVE" and res["outcome"] == "NO_MATCH_FOUND"
    unverified = screen(api, {**SAMIR_OTHER, "customer_ref": "C3", "dob_verified": False}, key=lendr)
    assert cand(unverified)["auto_decision"] is None and unverified["outcome"] == "ALERT"
    name_only = screen(api, {"customer_ref": "C4", "name": "Samir Example"}, key=lendr)
    assert cand(name_only)["auto_decision"] is None


# Audit
def test_every_step_audited_and_chain_verifies(api):
    res = screen(api, SAMIR_VERIFIED)
    api.post(f"/v1/cases/{res['case_id']}/decisions", headers=H(ANNA),
             json={"entity_ref": "SYN:samir-example", "action": "ESCALATE", "reason": "Needs MLRO view on the PEP role"})
    a = api.get("/v1/audit", headers=H(OLOF)).json()
    assert a["chain_ok"]
    events = [e["event"] for e in a["events"]]
    assert {"screened", "case_opened", "case_decision"} <= set(events)
    assert api.get("/v1/audit", headers=H(ANNA)).status_code == 403


def test_audit_tampering_detected(db):
    from nexus import audit
    from nexus.db import AuditEvent
    with db.begin() as s:
        ev = s.scalars(select(AuditEvent).where(AuditEvent.tenant_id == "system")).first()
        ev.data = {**ev.data, "tampered": True}
    with db() as s:
        ok, msg = audit.verify(s, "system")
        assert not ok and "content does not match" in msg


def test_unauthenticated_and_bad_keys_rejected(api):
    assert api.post("/v1/screenings", json=SAMIR_VERIFIED).status_code == 401
    assert api.post("/v1/screenings", json=SAMIR_VERIFIED, headers=H("nope")).status_code == 401
    assert api.post("/v1/screenings", json=SAMIR_VERIFIED, headers=H(OLOF)).status_code == 403  # auditor cannot screen
    assert api.post("/v1/admin/sources/SYN-EU/availability", json={"available": False}, headers=H(ANNA)).status_code == 403


def test_input_validation(api):
    bad = api.post("/v1/screenings", json={"customer_ref": "x", "name": "A", "dob": "12/05/1979"}, headers=H(ANNA))
    assert bad.status_code == 422
    bad = api.post("/v1/screenings", json={"customer_ref": "x", "name": "A", "nationality": "Sweden"}, headers=H(ANNA))
    assert bad.status_code == 422


# Storage: incremental, so a free 1 GB database lasts
def test_unchanged_download_adds_no_snapshot_and_changes_store_only_the_delta(db):
    from sqlalchemy import func
    from nexus.db import RecordVersion
    from nexus.fixtures import eu_v1
    with db.begin() as s:
        before_rows = s.scalar(select(func.count()).select_from(SnapshotRow))
        before_recs = s.scalar(select(func.count()).select_from(RecordVersion))
        again = eu_v1().model_copy(update={"version": "SYN-2026-11-02", "published_at": "2026-11-02T00:00:00Z"})
        res = sources.ingest(s, again, actor="t")
        assert res["status"] == "UNCHANGED"
        assert s.scalar(select(func.count()).select_from(SnapshotRow)) == before_rows
        res = sources.ingest(s, eu_v2_delisting(), actor="t")
        assert res["status"] == "PUBLISHED"
        assert s.scalar(select(func.count()).select_from(RecordVersion)) == before_recs + 1   # only the tombstone


def test_record_cache_never_mixes_databases(tmp_path):
    """Regression (found by the real-lists job): snapshot row IDs repeat across databases."""
    from nexus.db import make_engine, make_sessionmaker
    from nexus.fixtures import eu_v1, un_v1
    out = []
    for name, snap in (("a", un_v1()), ("b", eu_v1())):
        S = make_sessionmaker(make_engine(f"sqlite:///{tmp_path}/{name}.db"))
        with S.begin() as s:
            sources.register_source(s, snap.authority)
            res = sources.ingest(s, snap, actor="t")
            out.append({r.source_ref for r in sources.records_of(s.get(SnapshotRow, res["snapshot_id"]))})
    assert out[0] == {r.source_ref for r in un_v1().records}
    assert out[1] == {r.source_ref for r in eu_v1().records}


def test_delisting_tasks_only_where_the_bank_treats_the_customer_as_a_match(api):
    """Found while running the demo: a cleared false positive must not get a LIST_CHANGE task,
    and its suppression must survive a status-only change (the customer is still someone else)."""
    other = screen(api, SAMIR_OTHER)
    api.post(f"/v1/cases/{other['case_id']}/decisions", headers=H(ANNA), json={
        "entity_ref": "SYN:samir-example", "action": "FALSE_POSITIVE", "reason": "Verified DOB 1994 vs listed 1979"})
    hit = screen(api, SAMIR_VERIFIED)
    url = f"/v1/cases/{hit['case_id']}/decisions"
    ok = {"entity_ref": "SYN:samir-example", "action": "CONFIRMED_MATCH", "reason": "Passport and DOB match the listing"}
    api.post(url, json=ok, headers=H(ANNA)); api.post(url, json=ok, headers=H(BILAL))
    body = api.post("/v1/admin/snapshots", json=eu_v2_delisting().model_dump(mode="json"), headers=H(ADMIN)).json()
    assert len(body["monitoring"]["list_change_tasks"]) == 1                  # only the confirmed customer
    again = screen(api, SAMIR_OTHER)
    assert again["outcome"] == "NO_MATCH_FOUND" and cand(again)["suppressed_by"]


def test_api_docs_page_allowed_inline_bootstrap_but_ui_stays_strict(api):
    assert "'unsafe-inline'" in api.get("/docs").headers["Content-Security-Policy"].split("script-src")[1].split(";")[0]
    assert "'unsafe-inline'" not in api.get("/ui/login").headers["Content-Security-Policy"].split("script-src")[1].split(";")[0]


def test_rescreening_a_confirmed_match_links_to_the_existing_case(api):
    hit = screen(api, SAMIR_VERIFIED)
    url = f"/v1/cases/{hit['case_id']}/decisions"
    ok = {"entity_ref": "SYN:samir-example", "action": "CONFIRMED_MATCH", "reason": "Passport and DOB match the listing"}
    api.post(url, json=ok, headers=H(ANNA)); api.post(url, json=ok, headers=H(BILAL))
    again = screen(api, SAMIR_VERIFIED)
    assert again["outcome"] == "ALERT" and again["case_id"] == hit["case_id"]
    assert len(api.get("/v1/cases", headers=H(ANNA)).json()) == 1


# ---- real feeds drop delisted entries without a notice: small gaps publish, large ones wait for a person ----
def _big_snapshot(version, n, drop=()):
    from nexus.domain import Snapshot
    from nexus.fixtures import _p
    recs = [_p(f"BIG-{i:04d}", f"BIG:{i}", [f"Testperson Nummer{i:04d}x"], "BIG", "1970", ["SE"]) for i in range(n) if i not in drop]
    return Snapshot(authority="SYN-BIG", version=version, published_at=f"2026-12-{int(version[-2:]):02d}T00:00:00Z", records=recs)


def test_small_unexplained_disappearance_is_published_as_delisted_and_stays_so(db):
    from nexus import sources
    with db.begin() as s:
        sources.register_source(s, "SYN-BIG", "snapshot")
        sources.ingest(s, _big_snapshot("v-01", 1000))
        r = sources.ingest(s, _big_snapshot("v-02", 1000, drop={5, 6}))
        assert r["status"] == "PUBLISHED" and len(r["delisted"]) == 2
        r = sources.ingest(s, _big_snapshot("v-03", 1000, drop={5, 6, 8}))   # earlier tombstones must not cause a quarantine
        assert r["status"] == "PUBLISHED" and len(r["delisted"]) == 1


def test_large_disappearance_is_still_quarantined_and_redelivery_does_not_crash(db):
    from nexus import sources
    with db.begin() as s:
        sources.register_source(s, "SYN-BIG", "snapshot")
        sources.ingest(s, _big_snapshot("v-01", 1000))
        r = sources.ingest(s, _big_snapshot("v-02", 1000, drop=set(range(100))))
        assert r["status"] == "QUARANTINED"
        again = sources.ingest(s, _big_snapshot("v-02", 1000, drop=set(range(100))))
        assert again["status"] == "QUARANTINED" and again["duplicate"] is True and "note" in again


def test_quarantined_snapshot_redelivered_within_tolerance_is_approved(db, monkeypatch):
    from nexus import sources
    with db.begin() as s:
        sources.register_source(s, "SYN-BIG", "snapshot")
        sources.ingest(s, _big_snapshot("v-01", 1000))
        monkeypatch.setattr(sources, "IMPLICIT_DELIST_MAX", 0)           # old strict behaviour quarantines it
        assert sources.ingest(s, _big_snapshot("v-02", 1000, drop={7}))["status"] == "QUARANTINED"
        monkeypatch.setattr(sources, "IMPLICIT_DELIST_MAX", 100)         # new tolerance applies on re-delivery
        r = sources.ingest(s, _big_snapshot("v-02", 1000, drop={7}))
        assert r["status"] == "PUBLISHED" and len(r["delisted"]) == 1
