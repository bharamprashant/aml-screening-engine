"""Synthetic demo data. Every person, company and number here is fictional.

Scenario (docs/DEMO_SCRIPT.md):
* "Samir Example" is designated by the UN and the EU (synthetic programmes).
* Two customers share that name: one corroborated, one contradicted.
* A later EU snapshot delists him in the EU only; the UN designation stays.
* MOCK-PEP is a live provider (like a commercial PEP API) that can be switched off to
  show that an outage gives SCREENING_INCOMPLETE, never a clear result.
"""

from __future__ import annotations

import hashlib
import os
import secrets

from sqlalchemy.orm import Session

from . import audit, sources
from .db import ApiKey, Tenant
from .domain import RefDate, RefIdentifier, RefName, Snapshot, SourceRecord
from .policy import SourceRequirement, TenantPolicy


def _p(ref, ent, names, prog, dob=None, nat=(), ids=(), etype="person", cat="sanctions", listed="2021-03-01"):
    return SourceRecord(source_ref=ref, entity_ref=ent, entity_type=etype, programme=prog,
                        names=[RefName(full=n, kind="primary" if i == 0 else ("original_script" if not n.isascii() else "alias"),
                                       script="Latn" if n.isascii() else "Arab") for i, n in enumerate(names)],
                        dobs=[RefDate(value=d, precision="day" if len(d) == 10 else "year") for d in ([dob] if dob else [])],
                        nationalities=list(nat), identifiers=[RefIdentifier(**i) for i in ids], listed_on=listed,
                        category=cat, evidence_url="synthetic://fixture")


SAMIR_UN = _p("UN-SYN-001", "SYN:samir-example", ["Samir Example", "Samir Exampel", "سمير إكزامبل"], "UN-SYNTH-A",
              "1979-05-12", ["SY"], [{"type": "passport", "issuer": "SY", "value": "N0012345"}])
SAMIR_EU = _p("EU-SYN-9001", "SYN:samir-example", ["Samir Example", "Samir Al-Example"], "EU-SYNTH-SY",
              "1979-05-12", ["SY"], [{"type": "passport", "issuer": "SY", "value": "N0012345"}], listed="2021-06-15")


def un_v1() -> Snapshot:
    return Snapshot(authority="SYN-UN", version="SYN-2026-11-01", published_at="2026-11-01T00:00:00Z", records=[
        SAMIR_UN,
        _p("UN-SYN-002", "SYN:aleksandr-kuzmin", ["Aleksandr Kuzmin-Petrov", "Alexander Kuzmin"], "UN-SYNTH-B", "1966", ["RU"]),
        _p("UN-SYN-003", "SYN:abdulrahman-qasimi", ["Abdulrahman Yusuf Al-Qasimi", "Abu Yusuf"], "UN-SYNTH-A", "1980", ["YE"]),
        _p("UN-SYN-E01", "SYN:horn-relief", ["Horn Relief Foundation"], "UN-SYNTH-A", etype="organisation", nat=["SO"]),
    ])


def eu_v1() -> Snapshot:
    return Snapshot(authority="SYN-EU", version="SYN-2026-11-01", published_at="2026-11-01T00:00:00Z", records=[
        SAMIR_EU,
        _p("EU-SYN-9002", "SYN:asa-lindstrom", ["Åsa Lindström-Öberg", "Asa Lindstrom Oberg"], "EU-SYNTH-RU", "1971-08-30", ["SE", "RU"]),
        _p("EU-SYN-9003", "SYN:baltic-crescent", ["Baltic Crescent Shipping AB", "Baltic Crescent Shipping"], "EU-SYNTH-RU",
           etype="organisation", nat=["SE"], ids=[{"type": "org_number", "issuer": "SE", "value": "000000-0000"}]),
        _p("EU-SYN-9004", "SYN:aleksandr-kuzmin", ["Aleksandr Kuzmin-Petrov"], "EU-SYNTH-RU", "1966", ["RU"]),
    ])


def eu_v2_delisting() -> Snapshot:
    """Synthetic EU list removes Samir Example (explicit removal notice). The UN designation is untouched."""
    v1 = eu_v1()
    return Snapshot(authority="SYN-EU", version="SYN-2026-12-01", published_at="2026-12-01T00:00:00Z",
                    records=[r for r in v1.records if r.source_ref != "EU-SYN-9001"],
                    removals=[{"source_ref": "EU-SYN-9001", "delisted_on": "2026-12-01",
                               "notice_url": "synthetic://eu/notice/2026-12-01"}])


def eu_v2_truncated() -> Snapshot:
    """A broken download: half the records missing, no removal notices. Must be quarantined."""
    v1 = eu_v1()
    return Snapshot(authority="SYN-EU", version="SYN-2026-12-02-broken", published_at="2026-12-02T00:00:00Z",
                    records=v1.records[2:])


def pep_v1() -> Snapshot:
    return Snapshot(authority="MOCK-PEP", version="SYN-2026-11-15", published_at="2026-11-15T00:00:00Z", records=[
        _p("PEP-SYN-01", "SYN:erik-exempelsson", ["Erik Exempelsson"], "PEP: member of national parliament (since 2018)",
           "1968-02-02", ["SE"], cat="pep", listed=None),
        _p("PEP-SYN-02", "SYN:samir-example", ["Samir Example"], "PEP: former deputy minister (2012-2016)",
           "1979-05-12", ["SY"], cat="pep", listed=None),
    ], licence="MOCK provider; stands in for a licensed commercial PEP API")


DEMO_TENANTS = {
    "nordbank": TenantPolicy(tenant_id="nordbank", description="Swedish retail bank (fictional): conservative, every plausible hit to a human",
                             required_sources=[SourceRequirement(authority="SYN-UN"), SourceRequirement(authority="SYN-EU"),
                                               SourceRequirement(authority="MOCK-PEP")],
                             retrieval_threshold=75, auto_discount_on_contradiction=False),
    "lendr": TenantPolicy(tenant_id="lendr", description="Digital lender (fictional): verified contradicting evidence may close an alert",
                          required_sources=[SourceRequirement(authority="SYN-UN"), SourceRequirement(authority="SYN-EU")],
                          retrieval_threshold=80, auto_discount_on_contradiction=True, categories=["sanctions"]),
}

DEMO_USERS = [("anna", "analyst"), ("bilal", "reviewer"), ("maja", "mlro"), ("olof", "auditor"), ("admin", "admin")]


def hash_key(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def create_tenant(s: Session, policy: TenantPolicy, name: str) -> Tenant:
    t = s.get(Tenant, policy.tenant_id)
    if t is None:
        local_key = "" if os.environ.get("NEXUS_MASTER_KEY") else secrets.token_hex(32)
        t = Tenant(id=policy.tenant_id, name=name, hmac_key_hex=local_key, policy=policy.model_dump())
        s.add(t)
    else:
        t.policy = policy.model_dump()
    s.flush()
    return t


def create_key(s: Session, tenant_id: str, user: str, role: str, raw: str | None = None) -> str:
    raw = raw or "nx_" + secrets.token_urlsafe(24)
    if s.get(ApiKey, hash_key(raw)) is None:
        s.add(ApiKey(key_hash=hash_key(raw), tenant_id=tenant_id, user=user, role=role))
    s.flush()
    return raw


def demo_mode() -> bool:
    return os.environ.get("NEXUS_DEMO", "1") == "1"


def seed_demo(s: Session, predictable_keys: bool | None = None) -> dict[str, str]:
    """Load the synthetic sources and two fictional tenants. Returns their API keys.

    Locally (NEXUS_DEMO=1) the keys are predictable (demo-<tenant>-<user>) so the demo is easy
    to run. Hosted (NEXUS_DEMO=0) every key is random and returned once; nothing guessable exists."""
    predictable_keys = demo_mode() if predictable_keys is None else predictable_keys
    sources.register_source(s, "SYN-UN", "snapshot")
    sources.register_source(s, "SYN-EU", "snapshot")
    sources.register_source(s, "MOCK-PEP", "live")
    for snap, kind in ((un_v1(), "snapshot"), (eu_v1(), "snapshot"), (pep_v1(), "live")):
        sources.ingest(s, snap, actor="seed", kind=kind)
    keys = {}
    for tid, pol in DEMO_TENANTS.items():
        create_tenant(s, pol, tid.capitalize() + " (fictional)")
        for user, role in DEMO_USERS:
            raw = f"demo-{tid}-{user}" if predictable_keys else None   # predictable only in local demo mode
            raw = create_key(s, tid, user, role, raw)
            keys[f"{tid}/{user} ({role})"] = raw
    audit.record(s, "system", "seed", "demo_seeded", {"tenants": list(DEMO_TENANTS)})
    return keys
