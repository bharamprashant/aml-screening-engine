"""AML Nexus domain vocabulary.

Three axes are kept apart on purpose (docs/decisions/0004-result-axes.md):

* JobHealth: did the screening run completely against every required source?
* CandidateState: what the evidence says about one possible match.
* Decision: what a human (or an approved, logged policy rule) decided.

Mixing them is how systems end up returning "clear" when a feed was down.
"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field


class JobHealth(str, Enum):
    COMPLETE = "COMPLETE"
    SCREENING_INCOMPLETE = "SCREENING_INCOMPLETE"


class SourceStatus(str, Enum):
    OK = "OK"
    OK_LAST_KNOWN_GOOD = "OK_LAST_KNOWN_GOOD"   # feed down, snapshot still inside freshness policy
    SOURCE_UNAVAILABLE = "SOURCE_UNAVAILABLE"
    DATA_STALE = "DATA_STALE"


class Outcome(str, Enum):
    NO_MATCH_FOUND = "NO_MATCH_FOUND"           # only when JobHealth is COMPLETE
    ALERT = "ALERT"                             # at least one candidate needs a human
    SCREENING_INCOMPLETE = "SCREENING_INCOMPLETE"


class CandidateState(str, Enum):
    STRONG_MATCH_PENDING_REVIEW = "STRONG_MATCH_PENDING_REVIEW"
    POTENTIAL_MATCH = "POTENTIAL_MATCH"
    INSUFFICIENT_INFORMATION = "INSUFFICIENT_INFORMATION"
    LIKELY_DIFFERENT_PERSON = "LIKELY_DIFFERENT_PERSON"  # contradicting evidence; still shown, never hidden


class Decision(str, Enum):
    CONFIRMED_MATCH = "CONFIRMED_MATCH"
    FALSE_POSITIVE = "FALSE_POSITIVE"


class DesignationState(str, Enum):
    ACTIVE = "ACTIVE"
    AMENDED = "AMENDED"
    SUSPENDED = "SUSPENDED"
    DELISTED = "DELISTED"
    CORRECTED = "CORRECTED"
    UNKNOWN = "UNKNOWN"


APPLICABLE_STATES = {DesignationState.ACTIVE, DesignationState.AMENDED, DesignationState.CORRECTED}


class Agreement(str, Enum):
    AGREE = "AGREE"
    PARTIAL = "PARTIAL"          # e.g. same birth year, one side has the year only
    CONTRADICT = "CONTRADICT"
    UNKNOWN = "UNKNOWN"          # missing on one side: unknown, never a disagreement
    NOT_COMPARABLE = "NOT_COMPARABLE"


# ---------- reference data (what a source says) ----------

class RefName(BaseModel):
    full: str
    script: str = "Latn"
    kind: str = "primary"        # primary | alias | original_script


class RefDate(BaseModel):
    value: str                   # YYYY or YYYY-MM-DD
    precision: str = "day"       # day | year


class RefIdentifier(BaseModel):
    type: str                    # passport | national_id | org_number | lei
    issuer: str = ""             # ISO 3166-1 alpha-2, or "" where not applicable
    value: str


class SourceRecord(BaseModel):
    """One designation as published by one authority. Never merged across authorities."""
    source_ref: str              # the authority's own ID
    entity_ref: str              # curated identity link across sources (reviewable, not a merge)
    entity_type: str = "person"  # person | organisation
    programme: str
    names: list[RefName]
    dobs: list[RefDate] = Field(default_factory=list)
    nationalities: list[str] = Field(default_factory=list)
    identifiers: list[RefIdentifier] = Field(default_factory=list)
    status: DesignationState = DesignationState.ACTIVE
    listed_on: str | None = None          # legal effective date if the source gives it
    delisted_on: str | None = None
    evidence_url: str = ""
    category: str = "sanctions"           # sanctions | pep


class Snapshot(BaseModel):
    authority: str               # UN | EU | OFAC | UK | SE | MOCK-PEP
    version: str
    published_at: str            # when the authority published it (UTC ISO)
    records: list[SourceRecord]
    removals: list[dict] = Field(default_factory=list)  # explicit delisting notices
    licence: str = "synthetic-fixture"


# ---------- the request ----------

class SubjectIdentifier(BaseModel):
    type: str
    issuer: str = ""
    value: str
    verified: bool = False       # verified by an authorised source (eID, registry), not just typed in


class ScreeningRequestIn(BaseModel):
    customer_ref: str = Field(min_length=1, max_length=64)
    entity_type: str = Field(default="person", pattern="^(person|organisation)$")
    name: str = Field(min_length=1, max_length=300)
    dob: str | None = Field(default=None, pattern=r"^\d{4}(-\d{2}-\d{2})?$")
    dob_verified: bool = False   # DOB checked against an identity document or eID, not just typed in
    nationality: str | None = Field(default=None, pattern="^[A-Z]{2}$")
    identifiers: list[SubjectIdentifier] = Field(default_factory=list, max_length=10)
    monitor: bool = True         # add to ongoing monitoring


# ---------- the result ----------

class EvidenceFeature(BaseModel):
    id: str                      # E1, E2 ... cited by Assist
    attribute: str               # name | dob | nationality | identifier:<type>
    agreement: Agreement
    detail: str
    points: int                  # contribution to the identity-evidence score (uncalibrated)


class DesignationView(BaseModel):
    authority: str
    source_ref: str
    programme: str
    status: DesignationState
    listed_on: str | None
    delisted_on: str | None
    applicable: bool             # in this tenant's policy scope and currently in force
    snapshot_version: str
    category: str


class Candidate(BaseModel):
    entity_ref: str
    matched_name: str
    name_similarity: float       # 0-100, string evidence only
    name_codes: list[str]
    identity_evidence_score: int  # sum of points, uncalibrated; NOT a probability
    state: CandidateState
    state_reason: str
    evidence: list[EvidenceFeature]
    designations: list[DesignationView]
    alertable: bool
    suppressed_by: str | None = None
    auto_decision: Decision | None = None
    auto_decision_reason: str | None = None


class SourceView(BaseModel):
    authority: str
    kind: str                    # snapshot | live
    status: SourceStatus
    snapshot_version: str | None
    published_at: str | None
    detail: str
