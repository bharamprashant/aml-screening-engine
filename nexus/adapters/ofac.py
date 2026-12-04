"""OFAC Specially Designated Nationals (SDN) list, XML, from the Sanctions List Service.

Source: https://ofac.treasury.gov/sanctions-list-service
File:   https://sanctionslistservice.ofac.treas.gov/api/PublicationPreview/exports/SDN.XML
Shape (as published, namespace-agnostic here): sdnList/publshInformation/Publish_Date,
sdnEntry with uid, firstName, lastName, sdnType (Individual|Entity|Vessel|Aircraft),
programList/program, akaList/aka (firstName, lastName, category), idList/id
(idType, idNumber, idCountry), dateOfBirthList/dateOfBirthItem/dateOfBirth,
nationalityList/nationality/country, citizenshipList/citizenship/country.
Vessels and aircraft are skipped in M1 (asset screening is a later module).
Verified against the live file by the `real-lists` CI job (see docs/evidence/).
"""

from __future__ import annotations

import re
from datetime import datetime

from defusedxml import ElementTree as ET

from ..domain import RefDate, RefIdentifier, RefName, Snapshot, SourceRecord
from . import MAX_BYTES, children, country_code, descendants, join_name, local, text

AUTHORITY = "OFAC"


def _date(v: str) -> RefDate | None:
    v = v.strip()
    for fmt in ("%d %b %Y", "%Y-%m-%d"):
        try:
            return RefDate(value=datetime.strptime(v, fmt).strftime("%Y-%m-%d"), precision="day")
        except ValueError:
            pass
    m = re.search(r"\b(19|20)\d{2}\b", v)
    return RefDate(value=m.group(0), precision="year") if m else None


def parse(data: bytes, version: str | None = None) -> Snapshot:
    if len(data) > MAX_BYTES:
        raise ValueError("file too large")
    root = ET.fromstring(data, forbid_dtd=True)
    pub = ""
    for d in descendants(root, "Publish_Date"):
        pub = (d.text or "").strip()
    records = []
    for el in root.iter():
        if local(el.tag) != "sdnEntry":
            continue
        typ = text(el, "sdnType")
        if typ not in ("Individual", "Entity"):
            continue
        uid = text(el, "uid")
        primary = join_name(text(el, "firstName"), text(el, "lastName"))
        names = [RefName(full=primary)]
        for aka in descendants(el, "aka"):
            n = join_name(text(aka, "firstName"), text(aka, "lastName"))
            if n and n != primary:
                names.append(RefName(full=n, kind="alias" if text(aka, "category") == "strong" else "alias_weak"))
        dobs = [d for d in (_date(x.text or "") for x in descendants(el, "dateOfBirth")) if d]
        # Only nationality/citizenship, never address countries.
        nats = sorted({cc for cc in (country_code(text(x, "country"))
                                     for x in descendants(el, "nationality") + descendants(el, "citizenship")) if cc})
        ids = []
        for i in descendants(el, "id"):
            num = text(i, "idNumber")
            if not num:
                continue
            t = text(i, "idType").lower()
            ids.append(RefIdentifier(type="passport" if "passport" in t else "national_id" if "national id" in t else "other",
                                     issuer=country_code(text(i, "idCountry")) or "", value=num))
        progs = [p.text.strip() for p in descendants(el, "program") if p.text]
        records.append(SourceRecord(
            source_ref=uid, entity_ref=f"{AUTHORITY}:{uid}", entity_type="person" if typ == "Individual" else "organisation",
            programme=",".join(progs) or "OFAC", names=names, dobs=dobs, nationalities=nats, identifiers=ids,
            evidence_url="https://sanctionssearch.ofac.treas.gov/"))
    return Snapshot(authority=AUTHORITY, version=version or pub or "unknown", published_at=pub or "unknown",
                    records=records, licence="US Government work; see LICENCE_REGISTER.md")
