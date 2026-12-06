"""Nordic registry parsers (offline, shapes copied from the live Brreg and PRH responses) and the safe lookup route."""
from datetime import date

import pytest
from fastapi.testclient import TestClient

from nexus import registry
from nexus.api import create_app
from nexus.fixtures import seed_demo

TODAY = date(2026, 12, 6)

BRREG = {"organisasjonsnummer": "923609016", "navn": "EQUINOR ASA", "organisasjonsform": {"kode": "ASA", "beskrivelse": "Allmennaksjeselskap"},
         "stiftelsesdato": "1972-09-18", "registreringsdatoEnhetsregisteret": "1995-03-12", "antallAnsatte": 21182,
         "forretningsadresse": {"adresse": ["Forusbeen 50"], "postnummer": "4035", "poststed": "STAVANGER", "landkode": "NO"},
         "naeringskode1": {"kode": "06.100"}, "konkurs": False, "underAvvikling": False, "underTvangsavviklingEllerTvangsopplosning": False}

PRH = {"totalResults": 1, "companies": [{
    "businessId": {"value": "0112038-9", "registrationDate": "1978-03-15"},
    "names": [{"name": "Oy Nokia Ab", "type": "1", "registrationDate": "1900-01-01", "endDate": "1997-08-31"},
              {"name": "Nokia Oyj", "type": "1", "registrationDate": "1997-09-01"},
              {"name": "Vertu", "type": "3", "registrationDate": "2000-01-01"}],
    "mainBusinessLine": {"type": "70100"},
    "companyForms": [{"type": "17", "descriptions": [{"languageCode": "3", "description": "Public limited company"}]}],
    "companySituations": [],
    "addresses": [{"type": 2, "postCode": "00045", "postOfficeBox": "226", "postOffices": [{"city": "Nokia Group"}]},
                  {"type": 1, "street": "Karakaari", "buildingNumber": "7", "postCode": "02610", "postOffices": [{"city": "Espoo"}]}]}]}


def test_brreg_parse():
    r = registry.parse_brreg(BRREG, TODAY)
    assert r["name"] == "EQUINOR ASA" and r["form"] == "ASA" and r["active"] is True
    assert r["address"] == "Forusbeen 50, 4035 STAVANGER" and r["company_age_days"] > 19000


def test_brreg_flags_bankruptcy():
    r = registry.parse_brreg({**BRREG, "konkurs": True}, TODAY)
    assert r["active"] is False and r["status_flags"] == ["BANKRUPT"]


def test_prh_parse_uses_current_name_and_street_address():
    r = registry.parse_prh(PRH, TODAY)
    assert r["name"] == "Nokia Oyj" and r["address"] == "Karakaari 7, 02610 Espoo" and r["form_description"] == "Public limited company"
    assert r["active"] is True and r["company_age_days"] > 17000


def test_prh_situation_marks_inactive_and_missing_company_errors():
    j = {"companies": [{**PRH["companies"][0], "companySituations": [{"type": "KONKURSSI"}]}]}
    assert registry.parse_prh(j, TODAY)["active"] is False
    with pytest.raises(registry.RegistryError):
        registry.parse_prh({"companies": []})


def test_id_validation_blocks_url_injection():
    assert registry.valid_id("fi", "01120389") == "0112038-9"
    for c, i in (("NO", "923609016/../x"), ("NO", "12"), ("FI", "0112038-9?x=1"), ("SE", "5560000000"), ("NO", "9236090161")):
        with pytest.raises(registry.RegistryError):
            registry.valid_id(c, i)


@pytest.fixture
def api(tmp_path):
    app = create_app(f"sqlite:///{tmp_path}/r.db")
    with app.state.Session.begin() as s:
        seed_demo(s, predictable_keys=True)
    return TestClient(app)


def test_route_needs_key_and_valid_id_and_uses_lookup(api, monkeypatch):
    assert api.get("/v1/companies/NO/923609016").status_code == 401
    h = {"X-API-Key": "demo-nordbank-anna"}
    assert api.get("/v1/companies/NO/abc", headers=h).status_code == 422
    assert api.get("/v1/companies/SE/5560000000", headers=h).status_code == 422
    monkeypatch.setattr(registry, "_get", lambda url: BRREG)
    r = api.get("/v1/companies/NO/923609016", headers=h)
    assert r.status_code == 200 and r.json()["name"] == "EQUINOR ASA" and "NLOD" in r.json()["attribution"]
    def boom(url): raise registry.RegistryError("registry unavailable (URLError)")
    monkeypatch.setattr(registry, "_get", boom)
    assert api.get("/v1/companies/NO/923609016", headers=h).status_code == 502
