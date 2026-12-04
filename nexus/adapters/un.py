"""UN Security Council Consolidated List (XML).

Source: https://main.un.org/securitycouncil/en/content/un-sc-consolidated-list
File:   https://scsanctions.un.org/resources/xml/en/consolidated.xml
Shape (as published): CONSOLIDATED_LIST/INDIVIDUALS/INDIVIDUAL and .../ENTITIES/ENTITY with
DATAID, FIRST_NAME..FOURTH_NAME, UN_LIST_TYPE, REFERENCE_NUMBER, LISTED_ON, NAME_ORIGINAL_SCRIPT,
NATIONALITY/VALUE, *_ALIAS (QUALITY, ALIAS_NAME), INDIVIDUAL_DATE_OF_BIRTH (TYPE_OF_DATE, DATE|YEAR),
INDIVIDUAL_DOCUMENT (TYPE_OF_DOCUMENT, NUMBER, ISSUING_COUNTRY).
Verified against the live file by the `real-lists` CI job (see docs/evidence/).
"""

from __future__ import annotations

from defusedxml import ElementTree as ET

from ..domain import RefDate, RefIdentifier, RefName, Snapshot, SourceRecord
from . import MAX_BYTES, children, country_code, join_name, local, text

AUTHORITY = "UN"


def parse(data: bytes, version: str | None = None) -> Snapshot:
    if len(data) > MAX_BYTES:
        raise ValueError("file too large")
    root = ET.fromstring(data, forbid_dtd=True)
    generated = root.attrib.get("dateGenerated", "")
    records = []
    for el in root.iter():
        tag = local(el.tag)
        if tag not in ("INDIVIDUAL", "ENTITY"):
            continue
        person = tag == "INDIVIDUAL"
        dataid = text(el, "DATAID")
        ref = text(el, "REFERENCE_NUMBER") or dataid
        primary = join_name(text(el, "FIRST_NAME"), text(el, "SECOND_NAME"), text(el, "THIRD_NAME"), text(el, "FOURTH_NAME"))
        if not primary:
            continue
        names = [RefName(full=primary)]
        orig = text(el, "NAME_ORIGINAL_SCRIPT")
        if orig:
            names.append(RefName(full=orig, script="original", kind="original_script"))
        for a in children(el, "INDIVIDUAL_ALIAS" if person else "ENTITY_ALIAS"):
            an = text(a, "ALIAS_NAME")
            if an:
                names.append(RefName(full=an, kind="alias" if text(a, "QUALITY") != "Low" else "alias_low_quality"))
        dobs = []
        for d in children(el, "INDIVIDUAL_DATE_OF_BIRTH"):
            if text(d, "DATE"):
                dobs.append(RefDate(value=text(d, "DATE")[:10], precision="day"))
            elif text(d, "YEAR"):
                dobs.append(RefDate(value=text(d, "YEAR")[:4], precision="year"))
        nats = []
        for n in children(el, "NATIONALITY"):
            for v in children(n, "VALUE"):
                cc = country_code(v.text)
                if cc:
                    nats.append(cc)
        ids = []
        for doc in children(el, "INDIVIDUAL_DOCUMENT"):
            num = text(doc, "NUMBER")
            if not num:
                continue
            t = text(doc, "TYPE_OF_DOCUMENT").lower()
            ids.append(RefIdentifier(type="passport" if "passport" in t else "national_id" if "national" in t else "other",
                                     issuer=country_code(text(doc, "ISSUING_COUNTRY")) or "", value=num))
        records.append(SourceRecord(
            source_ref=ref, entity_ref=f"{AUTHORITY}:{dataid or ref}", entity_type="person" if person else "organisation",
            programme=text(el, "UN_LIST_TYPE") or "UN", names=names, dobs=dobs, nationalities=sorted(set(nats)),
            identifiers=ids, listed_on=(text(el, "LISTED_ON") or None) and text(el, "LISTED_ON")[:10],
            evidence_url="https://main.un.org/securitycouncil/en/content/un-sc-consolidated-list"))
    return Snapshot(authority=AUTHORITY, version=version or generated or "unknown", published_at=generated or "unknown",
                    records=records, licence="UN Security Council Consolidated List, public; see LICENCE_REGISTER.md")
