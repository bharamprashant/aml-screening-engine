"""Mock filing: draft from a case, checks, approval by a second person, simulated submission, refile, pack."""
from .conftest import H, SAMIR_VERIFIED
from .test_acceptance import ANNA, BILAL, OLOF, screen

ENT = "SYN:samir-example"
OK = {"entity_ref": ENT, "action": "CONFIRMED_MATCH", "reason": "Passport and DOB match the UN record"}


def closed_case(api):
    cid = screen(api, SAMIR_VERIFIED)["case_id"]
    api.post(f"/v1/cases/{cid}/decisions", json=OK, headers=H(ANNA))
    api.post(f"/v1/cases/{cid}/decisions", json=OK, headers=H(BILAL))
    return cid


def test_cannot_draft_before_a_match_is_confirmed(api):
    cid = screen(api, SAMIR_VERIFIED)["case_id"]
    r = api.post(f"/v1/cases/{cid}/report", headers=H(ANNA))
    assert r.status_code == 409 and "nothing to report" in r.json()["detail"]


def test_full_mock_filing_flow(api):
    cid = closed_case(api)
    d = api.post(f"/v1/cases/{cid}/report", headers=H(ANNA))
    assert d.status_code == 201
    r = d.json()
    rid = r["report_id"]
    assert r["status"] == "DRAFT" and r["mock"] is True and "nothing was sent" in r["notice"]
    assert [c["check"] for c in r["checks"] if not c["ok"]] == ["Analyst has reviewed and saved the draft"]
    assert r["clock"]["state"] == "OPEN" and "Samir Example" in r["narrative"] and ENT in str(r["fields"])
    assert api.post(f"/v1/cases/{cid}/report", headers=H(ANNA)).status_code == 409        # one report per case
    # checks fail until the analyst adds what the record does not show
    bad = api.patch(f"/v1/reports/{rid}", json={"narrative": "Too short [TODO]"}, headers=H(ANNA)).json()
    assert [c["check"] for c in bad["checks"] if not c["ok"]]
    assert api.post(f"/v1/reports/{rid}/approve", headers=H(BILAL)).status_code == 409
    good = "Confirmed sanctions-list match. " * 8
    ok = api.patch(f"/v1/reports/{rid}", json={"narrative": good}, headers=H(ANNA)).json()
    assert all(c["ok"] for c in ok["checks"])
    # drafter cannot approve; auditor cannot; a different reviewer can
    assert api.post(f"/v1/reports/{rid}/approve", headers=H(ANNA)).status_code == 409
    assert api.post(f"/v1/reports/{rid}/approve", headers=H(OLOF)).status_code == 409
    assert api.post(f"/v1/reports/{rid}/submit", headers=H(BILAL)).status_code == 409     # not approved yet
    ap = api.post(f"/v1/reports/{rid}/approve", headers=H(BILAL)).json()
    assert ap["status"] == "APPROVED" and ap["approvals"][0]["user"]
    assert api.patch(f"/v1/reports/{rid}", json={"narrative": good + "x"}, headers=H(ANNA)).status_code == 409   # frozen
    sub = api.post(f"/v1/reports/{rid}/submit", headers=H(BILAL)).json()
    rc = sub["receipt"]
    assert sub["status"] == "SUBMITTED_MOCK" and rc["mock"] is True and rc["sent"] is False
    assert rc["receipt_id"].startswith("MOCK-") and len(rc["payload_sha256"]) == 64
    assert sub["clock"]["state"] == "FILED_ON_TIME" and sub["status_tracking"]
    assert api.post(f"/v1/reports/{rid}/submit", headers=H(BILAL)).status_code == 409     # not twice
    # refile: new version pointing back
    n = api.post(f"/v1/reports/{rid}/refile", headers=H(ANNA))
    assert n.status_code == 201 and n.json()["version"] == 2 and n.json()["prior_report_id"] == rid
    assert n.json()["report_type"] == "CONTINUING_ACTIVITY" and n.json()["status"] == "DRAFT"
    assert api.post(f"/v1/reports/{rid}/refile", headers=H(ANNA)).status_code == 409
    # evidence pack and period export carry the audit trail
    pk = api.get(f"/v1/reports/{rid}/pack", headers=H(OLOF)).json()
    events = [e["event"] for e in pk["audit_events"]]
    assert {"report_drafted", "report_approved", "report_submitted_mock"} <= set(events) and pk["audit_chain"]["intact"]
    ex = api.get("/v1/reports/export", headers=H(OLOF)).json()
    assert ex["count"] == 2 and "nothing was sent" in ex["notice"]
    assert len(api.get("/v1/reports?status=SUBMITTED_MOCK", headers=H(OLOF)).json()) == 1


def test_overdue_clock_and_ui_pages(api):
    from datetime import timedelta
    from nexus.db import FilingReport
    cid = closed_case(api)
    rid = api.post(f"/v1/cases/{cid}/report", headers=H(ANNA)).json()["report_id"]
    with api.app.state.Session.begin() as s:
        r = s.get(FilingReport, rid)
        r.due_at = r.due_at - timedelta(days=10)
    assert api.get(f"/v1/reports/{rid}", headers=H(ANNA)).json()["clock"]["state"] == "OVERDUE"
    api.post("/ui/login", data={"key": BILAL}, follow_redirects=False)
    page = api.get("/ui/reports")
    assert page.status_code == 200 and "SIMULATION" in page.text and rid in page.text and "overdue" in page.text
    page = api.get(f"/ui/reports/{rid}")
    assert page.status_code == 200 and "nothing on this page is sent" in page.text and "Approve" in page.text
    assert rid in api.get(f"/ui/cases/{cid}").text
    # UI actions: approve is refused for the drafter, with the reason shown
    api.post("/ui/login", data={"key": ANNA}, follow_redirects=False)
    done = api.post(f"/ui/reports/{rid}/approve", follow_redirects=False)
    assert done.status_code == 303 and "error=" in done.headers["location"]
