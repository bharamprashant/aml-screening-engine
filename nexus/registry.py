"""Nordic company-register lookups (KYB side): Norway (Brreg) and Finland (PRH) open data.

Both are free, no key. Brreg: NLOD licence (attribution). PRH: CC BY 4.0 (attribution).
Sweden (Bolagsverket) needs a free account and is not built yet.

Safety: the host is fixed in code, the id is validated by regex before it is put in a URL, the response
size is capped, redirects are not followed, and only these two hosts are ever contacted. Parsing is a
pure function over JSON so it is tested offline (the build sandbox cannot reach these hosts).
"""
from __future__ import annotations

import json
import re
import urllib.request
from datetime import date, datetime
from typing import Any

MAX_BYTES = 2_000_000
TIMEOUT = 10
ATTRIBUTION = {
    "NO": "Data from Brønnøysundregistrene (Enhetsregisteret), licence NLOD 2.0",
    "FI": "Data from the Finnish Patent and Registration Office (PRH), licence CC BY 4.0",
}
_ID = {"NO": re.compile(r"^\d{9}$"), "FI": re.compile(r"^\d{7}-?\d$")}


class RegistryError(Exception):
    pass


def valid_id(country: str, ident: str) -> str:
    country = (country or "").upper()
    if country not in _ID:
        raise RegistryError("country not supported: use NO or FI (SE needs a Bolagsverket account, not built)")
    ident = (ident or "").strip().replace(" ", "")
    if not _ID[country].match(ident):
        raise RegistryError(f"invalid {country} company number")
    if country == "FI" and "-" not in ident:
        ident = ident[:7] + "-" + ident[7:]
    return ident


def _age_days(d: str | None, today: date | None = None) -> int | None:
    try:
        return ((today or date.today()) - datetime.strptime(d[:10], "%Y-%m-%d").date()).days
    except Exception:
        return None


def parse_brreg(j: dict, today: date | None = None) -> dict:
    a = j.get("forretningsadresse") or j.get("postadresse") or {}
    reg = j.get("stiftelsesdato") or j.get("registreringsdatoEnhetsregisteret")
    flags = [k for k, v in (("BANKRUPT", j.get("konkurs")), ("UNDER_WINDING_UP", j.get("underAvvikling")),
                            ("UNDER_FORCED_DISSOLUTION", j.get("underTvangsavviklingEllerTvangsopplosning"))) if v]
    return {
        "country": "NO", "company_no": j.get("organisasjonsnummer"), "name": j.get("navn"),
        "form": (j.get("organisasjonsform") or {}).get("kode"),
        "form_description": (j.get("organisasjonsform") or {}).get("beskrivelse"),
        "registered": reg, "company_age_days": _age_days(reg, today),
        "address": ", ".join([*(a.get("adresse") or []), " ".join(x for x in (a.get("postnummer"), a.get("poststed")) if x)]).strip(", "),
        "industry_code": (j.get("naeringskode1") or {}).get("kode"),
        "employees": j.get("antallAnsatte"), "status_flags": flags, "active": not flags,
        "source": "Brreg", "attribution": ATTRIBUTION["NO"],
    }


def parse_prh(j: dict, today: date | None = None) -> dict:
    cos = j.get("companies") or []
    if not cos:
        raise RegistryError("company not found")
    c = cos[0]
    names = [n for n in c.get("names") or [] if not n.get("endDate")]
    names.sort(key=lambda n: (str(n.get("type")) != "1", n.get("registrationDate") or ""))
    addr = next((x for x in c.get("addresses") or [] if x.get("type") == 1), None) or next(iter(c.get("addresses") or []), {})
    po = addr.get("postOffices") or []
    city = (po[0].get("city") if po and isinstance(po[0], dict) else None) or (po[0] if po and isinstance(po[0], str) else "")
    street = " ".join(x for x in (addr.get("street"), addr.get("buildingNumber")) if x)
    reg = (c.get("businessId") or {}).get("registrationDate") or c.get("registrationDate")
    forms = c.get("companyForms") or []
    desc = next((d.get("description") for d in (forms[0].get("descriptions") or []) if d.get("languageCode") in ("3", "EN", "en")), None) if forms else None
    situations = [str(s.get("type")) for s in c.get("companySituations") or []]
    return {
        "country": "FI", "company_no": (c.get("businessId") or {}).get("value"),
        "name": names[0].get("name") if names else None,
        "form": forms[0].get("type") if forms else None, "form_description": desc,
        "registered": reg, "company_age_days": _age_days(reg, today),
        "address": ", ".join(x for x in (street, " ".join(y for y in (addr.get("postCode"), city) if y)) if x),
        "industry_code": (c.get("mainBusinessLine") or {}).get("type"),
        "employees": None, "status_flags": [f"SITUATION_{t}" for t in situations], "active": not situations,
        "source": "PRH", "attribution": ATTRIBUTION["FI"],
    }


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def _get(url: str) -> Any:
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "aml-nexus/0.6 (demo; contact via GitHub)"})
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(req, timeout=TIMEOUT) as r:   # nosec: fixed hosts, id validated
            raw = r.read(MAX_BYTES + 1)
    except Exception as e:
        raise RegistryError(f"registry unavailable ({type(e).__name__})")
    if len(raw) > MAX_BYTES:
        raise RegistryError("response too large")
    return json.loads(raw)


def lookup(country: str, ident: str) -> dict:
    ident = valid_id(country, ident)
    if country.upper() == "NO":
        return parse_brreg(_get(f"https://data.brreg.no/enhetsregisteret/api/enheter/{ident}"))
    return parse_prh(_get(f"https://avoindata.prh.fi/opendata-ytj-api/v3/companies?businessId={ident}"))
