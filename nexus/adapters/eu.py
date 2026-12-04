"""EU Financial Sanctions Files (FSF), consolidated list XML (v1.1 schema).

Source: https://finance.ec.europa.eu/eu-and-world/sanctions-restrictive-measures/overview-sanctions-and-related-resources_en
File:   https://webgate.ec.europa.eu/fsd/fsf/public/files/xmlFullSanctionsList_1_1/content?token=<public token>
Shape (as published): export/sanctionEntity[@logicalId] with subjectType[@code=person|enterprise],
nameAlias[@wholeName, @nameLanguage], birthdate[@birthdate|@year], citizenship[@countryIso2Code],
identification[@number, @countryIso2Code, @identificationTypeCode], regulation[@programme, @publicationDate].
Verified against the live file by the `real-lists` CI job (see docs/evidence/).
"""

from __future__ import annotations

from defusedxml import ElementTree as ET

from ..domain import RefDate, RefIdentifier, RefName, Snapshot, SourceRecord
from . import MAX_BYTES, children, local

AUTHORITY = "EU"


def parse(data: bytes, version: str | None = None) -> Snapshot:
    if len(data) > MAX_BYTES:
        raise ValueError("file too large")
    root = ET.fromstring(data, forbid_dtd=True)
    generated = root.attrib.get("generationDate", "")
    records = []
    for el in root.iter():
        if local(el.tag) != "sanctionEntity":
            continue
        lid = el.attrib.get("logicalId", "")
        st = children(el, "subjectType")
        code = st[0].attrib.get("code", "") if st else ""
        names = []
        for na in children(el, "nameAlias"):
            w = (na.attrib.get("wholeName") or "").strip()
            if w and all(w != n.full for n in names):
                names.append(RefName(full=w, kind="primary" if not names else "alias",
                                     script="Latn" if na.attrib.get("nameLanguage", "") in ("", "EN") else na.attrib.get("nameLanguage")))
        if not names:
            continue
        dobs = []
        for b in children(el, "birthdate"):
            if b.attrib.get("birthdate"):
                dobs.append(RefDate(value=b.attrib["birthdate"][:10], precision="day"))
            elif b.attrib.get("year"):
                dobs.append(RefDate(value=b.attrib["year"][:4], precision="year"))
        nats = sorted({c.attrib.get("countryIso2Code") for c in children(el, "citizenship")
                       if c.attrib.get("countryIso2Code") and c.attrib.get("countryIso2Code") != "00"})
        ids = []
        for i in children(el, "identification"):
            num = (i.attrib.get("number") or "").strip()
            if num:
                t = (i.attrib.get("identificationTypeCode") or "").lower()
                ids.append(RefIdentifier(type="passport" if t == "passport" else "national_id" if t in ("id", "nationalid") else "other",
                                         issuer=(i.attrib.get("countryIso2Code") or "").replace("00", ""), value=num))
        regs = children(el, "regulation")
        programme = regs[0].attrib.get("programme", "EU") if regs else "EU"
        listed = regs[0].attrib.get("publicationDate") if regs else None
        records.append(SourceRecord(
            source_ref=lid, entity_ref=f"{AUTHORITY}:{lid}", entity_type="person" if code == "person" else "organisation",
            programme=programme, names=names, dobs=dobs, nationalities=nats, identifiers=ids,
            listed_on=listed[:10] if listed else None,
            evidence_url="https://finance.ec.europa.eu/eu-and-world/sanctions-restrictive-measures/overview-sanctions-and-related-resources_en"))
    return Snapshot(authority=AUTHORITY, version=version or generated or "unknown", published_at=generated or "unknown",
                    records=records, licence="EU FSF consolidated list; see LICENCE_REGISTER.md")
