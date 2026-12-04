"""Hardening checks: headers, rate limit, server-secret identifier keys, no guessable keys when hosted."""
import importlib

from fastapi.testclient import TestClient
from sqlalchemy import select

from nexus.api import create_app
from nexus.db import ApiKey, Tenant
from nexus.fixtures import seed_demo, hash_key


def test_security_headers(api):
    r = api.get("/ui/login")
    for h in ("Content-Security-Policy", "X-Frame-Options", "X-Content-Type-Options", "Referrer-Policy"):
        assert h in r.headers
    assert "frame-ancestors 'none'" in r.headers["Content-Security-Policy"]


def test_rate_limit(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_RATE_LIMIT_PER_MIN", "5")
    import nexus.security as sec
    importlib.reload(sec)
    import nexus.api as api_mod
    importlib.reload(api_mod)
    app = api_mod.create_app(f"sqlite:///{tmp_path}/rl.db")
    c = TestClient(app)
    codes = [c.get("/v1/policy", headers={"X-API-Key": "x"}).status_code for _ in range(7)]
    assert codes[-1] == 429
    monkeypatch.delenv("NEXUS_RATE_LIMIT_PER_MIN")
    importlib.reload(sec)
    importlib.reload(api_mod)


def test_master_key_keeps_identifier_key_out_of_database(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_MASTER_KEY", "test-master-secret-not-real")
    monkeypatch.setenv("NEXUS_DEMO", "0")
    app = create_app(f"sqlite:///{tmp_path}/mk.db")
    with app.state.Session.begin() as s:
        keys = seed_demo(s)
    with app.state.Session() as s:
        assert all(t.hmac_key_hex == "" for t in s.scalars(select(Tenant)).all())
        assert s.get(ApiKey, hash_key("demo-nordbank-anna")) is None          # nothing guessable when hosted
    anna = next(v for k, v in keys.items() if k.startswith("nordbank/anna"))
    c = TestClient(app)
    r = c.post("/v1/screenings", headers={"X-API-Key": anna}, json={
        "customer_ref": "M1", "name": "Samir Example", "dob": "1979-05-12", "nationality": "SY",
        "identifiers": [{"type": "passport", "issuer": "SY", "value": "N0012345", "verified": True}]}).json()
    assert r["candidates"][0]["state"] == "STRONG_MATCH_PENDING_REVIEW"     # blind index still works
    assert "demo-nordbank-anna" not in c.get("/ui/login").text
