"""Public access guarantees: Try-it stores nothing; playground keys are limited; reset wipes data."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from nexus.api import create_app
from nexus.db import AuditEvent, Case, Customer, Screening
from nexus import public
from nexus.__main__ import main as cli


@pytest.fixture
def pub(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_PUBLIC", "1")
    monkeypatch.setenv("NEXUS_PUBLIC_SOURCES", "SYN-UN,SYN-EU")     # synthetic stand-ins for the real lists
    monkeypatch.setenv("NEXUS_DATABASE_URL", f"sqlite:///{tmp_path}/pub.db")
    cli(["playground-reset"])
    app = create_app(f"sqlite:///{tmp_path}/pub.db")
    return TestClient(app), app


def counts(app):
    with app.state.Session() as s:
        return tuple(s.scalar(select(func.count()).select_from(m)) for m in (Customer, Screening, Case, AuditEvent))


def test_try_it_stores_nothing(pub):
    c, app = pub
    before = counts(app)
    r = c.post("/v1/sandbox/screenings", json={"name": "Samir Example", "dob": "1979-05-12"})
    assert r.status_code == 200 and r.json()["stored"] is False
    assert r.json()["candidates"][0]["entity_ref"] == "SYN:samir-example"
    page = c.post("/try", data={"name": "Samir Example"})
    assert page.status_code == 200 and "SYN:samir-example" in page.text
    assert counts(app) == before


def test_try_it_rejects_identifiers_and_bad_input(pub):
    c, _ = pub
    r = c.post("/v1/sandbox/screenings", json={"name": "X", "identifiers": [{"type": "passport", "value": "1"}]})
    assert r.status_code == 422
    assert c.post("/v1/sandbox/screenings", json={"name": "Samir Example", "dob": "12/05/1979"}).status_code == 422


def test_playground_keys_cannot_administer(pub):
    c, _ = pub
    h = {"X-API-Key": public.PLAYGROUND_KEYS["analyst"]}
    assert c.post("/v1/admin/sources/SYN-EU/availability", json={"available": False}, headers=h).status_code == 403
    assert c.get("/v1/cases", headers=h).status_code == 200
    assert c.get("/v1/audit", headers={"X-API-Key": public.PLAYGROUND_KEYS["auditor"]}).json()["chain_ok"]


def test_playground_reset_wipes_visitor_data(pub, tmp_path):
    c, app = pub
    h = {"X-API-Key": public.PLAYGROUND_KEYS["analyst"]}
    c.post("/v1/screenings", headers=h, json={"customer_ref": "VISITOR", "name": "Someone Typed This"})
    with app.state.Session() as s:
        assert s.scalar(select(func.count()).select_from(Customer).where(Customer.customer_ref == "VISITOR")) == 1
    cli(["playground-reset"])
    with app.state.Session() as s:
        assert s.scalar(select(func.count()).select_from(Customer).where(Customer.customer_ref == "VISITOR")) == 0
        assert s.scalar(select(func.count()).select_from(Customer).where(Customer.tenant_id == "playground")) == len(public.PLAYGROUND_SEED)


def test_landing_and_privacy_pages(pub):
    c, _ = pub
    assert "playground-analyst" in c.get("/").text
    assert "not stored" in c.get("/privacy").text


def test_public_endpoints_off_unless_enabled(api):
    assert api.post("/v1/sandbox/screenings", json={"name": "Samir Example"}).status_code == 404
    assert api.get("/try").status_code == 404


def test_sandbox_accepts_camel_case_and_try_prefills(pub):
    client, _ = pub
    r = client.post("/v1/sandbox/screenings", json={"firstName": "Anna", "lastName": "Lindqvist", "birthDate": "1985-04-12"})
    assert r.status_code == 200, r.text
    assert client.get("/try?name=Kim+Jong-un&dob=1984-01-08").status_code == 200
    assert 'value="Kim Jong-un"' in client.get("/try?name=Kim+Jong-un").text


def test_login_page_offers_playground_keys_and_docs_csp_allows_cdn(pub):
    c = pub[0] if isinstance(pub, tuple) else pub
    r = c.get("/ui/login")
    assert r.status_code == 200 and "playground-analyst" in r.text and "Sign in as reviewer" in r.text
    d = c.get("/docs")
    assert d.status_code == 200 and "cdn.jsdelivr.net" in d.headers["content-security-policy"].split("style-src")[1].split(";")[0]
    assert "cdn.jsdelivr.net" not in c.get("/try").headers["content-security-policy"].split("style-src")[1].split(";")[0]


def test_try_page_has_swedish_industry_examples(pub):
    c = pub[0] if isinstance(pub, tuple) else pub
    t = c.get("/try").text
    assert "Swedish industry examples" in t and "Sovcomflot" in t and "%D0%9C" in t


def test_openapi_is_documented_for_every_route(pub):
    from nexus.apidocs import META
    c = pub[0]
    spec = c.get("/openapi.json").json()
    assert "ApiKey" in spec["components"]["securitySchemes"] and "Start in 60 seconds" in spec["info"]["description"]
    missing = [(m.upper(), p) for p, ops in spec["paths"].items() for m in ops if (m.upper(), p) not in META]
    assert not missing, missing
    op = spec["paths"]["/v1/screenings"]["post"]
    assert op["summary"] and "curl" in op["description"] and op["security"] == [{"ApiKey": []}]
    assert not any(p["name"].lower() == "x-api-key" for p in op.get("parameters", []))
    assert spec["paths"]["/v1/sandbox/screenings"]["post"]["requestBody"]["content"]["application/json"]["example"]["name"]


def test_sandbox_result_carries_assist(pub):
    c = pub[0]
    r = c.post("/v1/sandbox/screenings", json={"name": "Samir Example", "entity_type": "person"}).json()
    cands = r["candidates"]
    assert cands and all("assist" in x and x["assist"]["decision"] is None for x in cands)
    assert all(s["cites"] for x in cands for s in x["assist"]["sentences"])


def test_rate_limit_is_friendly_for_browsers(pub, monkeypatch):
    import nexus.security as sec
    monkeypatch.setattr(sec, "PUBLIC_LIMIT", 3)
    c = pub[0]
    codes = [c.post("/try", data={"name": "Samir Example"}, headers={"accept": "text/html"}) for _ in range(6)]
    last = codes[-1]
    assert last.status_code == 429 and "Too many requests" in last.text
    j = c.post("/v1/sandbox/screenings", json={"name": "Samir Example"})
    assert j.status_code == 429 and j.json()["detail"] == "rate limit exceeded"


def test_source_dates_one_format_and_ring_links_once(pub):
    from nexus.api import _listdate
    assert _listdate("12/10/2026") == "list dated 2026-12-10"
    assert _listdate("2026-12-11T00:00:05.405Z") == "list dated 2026-12-11"
    assert _listdate("SYN-2026-11-01") == "SYN-2026-11-01" and _listdate(None) == "—"
    from nexus.fraud import _unique_edges
    assert _unique_edges([("a", "b", "iban"), ("b", "a", "iban"), ("a", "b", "phone")]) == [("a", "b", "iban"), ("a", "b", "phone")]


def test_changes_and_evidence_pages_are_public_and_store_nothing(pub):
    c, app = pub
    before = counts(app)
    r = c.get("/changes")
    assert r.status_code == 200 and "List changes and freshness" in r.text and "SCREENING_INCOMPLETE" in r.text
    e = c.get("/evidence")
    assert e.status_code == 200 and "exact-name baseline" in e.text and "not a benchmark" in e.text
    assert counts(app) == before


def test_changes_page_shows_checks_from_audit_trail(pub, tmp_path):
    from nexus.db import utcnow
    from nexus import audit
    c, app = pub
    with app.state.Session() as s:
        audit.record(s, "system", "ingestor", "snapshot_published",
                     {"authority": "SYN-UN", "version": "2026-12-19", "added": ["UN:1", "UN:2"], "changed": [], "delisted": ["UN:9"], "records": 10})
        s.commit()
    page = c.get("/changes").text
    assert "new version published" in page and "UN:1" in page and "UN:9" in page


def test_changes_pages_404_when_public_off(tmp_path, monkeypatch):
    monkeypatch.delenv("NEXUS_PUBLIC", raising=False)
    app = create_app(f"sqlite:///{tmp_path}/off.db")
    c = TestClient(app)
    assert c.get("/changes").status_code == 404 and c.get("/evidence").status_code == 404


def test_download_follows_a_cookie_gated_redirect():
    """A host that redirects in a loop until it has set a cookie must still deliver the file."""
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from nexus.__main__ import download

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            if "ok=1" in (self.headers.get("Cookie") or ""):
                body = b"<?xml version='1.0'?><list/>"
                self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
            else:
                self.send_response(307); self.send_header("Set-Cookie", "ok=1; Path=/"); self.send_header("Location", self.path); self.end_headers()
        def log_message(self, *a): pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        assert download(f"http://127.0.0.1:{srv.server_port}/x", attempts=1).startswith(b"<?xml")
    finally:
        srv.shutdown()
