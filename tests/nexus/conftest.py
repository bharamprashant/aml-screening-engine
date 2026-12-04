import pytest
from fastapi.testclient import TestClient

from nexus.api import create_app
from nexus.db import Tenant, make_engine, make_sessionmaker
from nexus.fixtures import seed_demo


@pytest.fixture
def db(tmp_path):
    eng = make_engine(f"sqlite:///{tmp_path}/t.db")
    S = make_sessionmaker(eng)
    with S.begin() as s:
        seed_demo(s)
    return S


@pytest.fixture
def api(tmp_path):
    url = f"sqlite:///{tmp_path}/api.db"
    app = create_app(url)
    with app.state.Session.begin() as s:
        seed_demo(s)
    return TestClient(app)


def H(key):
    return {"X-API-Key": key}


SAMIR_VERIFIED = {"customer_ref": "C1", "name": "Samir Example", "dob": "1979-05-12", "nationality": "SY",
                  "identifiers": [{"type": "passport", "issuer": "SY", "value": "N0012345", "verified": True}]}
SAMIR_OTHER = {"customer_ref": "C2", "name": "Samir Example", "dob": "1994-02-03", "dob_verified": True, "nationality": "SE"}
