"""Runs the core flow on PostgreSQL when NEXUS_TEST_PG_URL is set (CI service container, docker compose)."""
import os

import pytest
from fastapi.testclient import TestClient

from nexus.api import create_app
from nexus.db import Base, make_engine
from nexus.fixtures import eu_v2_delisting, seed_demo

PG = os.environ.get("NEXUS_TEST_PG_URL")
pytestmark = pytest.mark.skipif(not PG, reason="set NEXUS_TEST_PG_URL to run against PostgreSQL")


def test_core_flow_on_postgres():
    Base.metadata.drop_all(make_engine(PG))
    app = create_app(PG)
    with app.state.Session.begin() as s:
        seed_demo(s)
    c = TestClient(app)
    h = {"X-API-Key": "demo-nordbank-anna"}
    body = {"customer_ref": "PG1", "name": "Samir Example", "dob": "1979-05-12", "nationality": "SY",
            "identifiers": [{"type": "passport", "issuer": "SY", "value": "N0012345", "verified": True}]}
    r = c.post("/v1/screenings", json=body, headers=h).json()
    assert r["outcome"] == "ALERT" and r["candidates"][0]["state"] == "STRONG_MATCH_PENDING_REVIEW"
    d = c.post("/v1/admin/snapshots", json=eu_v2_delisting().model_dump(mode="json"),
               headers={"X-API-Key": "demo-nordbank-admin"}).json()
    assert d["status"] == "PUBLISHED" and d["delisted"] == ["SYN:samir-example"]
    assert c.post(f"/v1/screenings/{r['screening_id']}/replay", headers=h).json()["identical"] is True
    assert c.get("/v1/audit", headers={"X-API-Key": "demo-nordbank-olof"}).json()["chain_ok"]
    assert c.get(f"/v1/cases/{r['case_id']}", headers={"X-API-Key": "demo-lendr-anna"}).status_code == 404
