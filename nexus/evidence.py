"""Evidence evaluation: from 'the names look alike' to 'what do we actually know?'.

Name similarity comes from the existing engine (amlscreen.matcher). Everything else is
compared attribute by attribute, each with its own agreement value and points. The
points are a transparent, UNCALIBRATED rule score (docs/decisions/0006-evidence-points.md);
they are not a probability.

Classification rules, in order (each candidate gets the reason it fired on):
1. A verified identifier agrees and nothing strong contradicts   -> STRONG_MATCH_PENDING_REVIEW
2. Strong contradiction, no identifier agreement                  -> LIKELY_DIFFERENT_PERSON
3. Strong name + exact DOB + (nationality or identifier) agree,
   no contradictions                                              -> STRONG_MATCH_PENDING_REVIEW
4. Nothing corroborates and nothing contradicts                   -> INSUFFICIENT_INFORMATION
5. Otherwise                                                      -> POTENTIAL_MATCH
No rule confirms or rejects on the name alone.
"""

from __future__ import annotations

from amlscreen.matcher import compare_names

from .domain import (APPLICABLE_STATES, Agreement, Candidate, CandidateState, Decision, DesignationView,
                     EvidenceFeature, SourceRecord)
from .identifiers import blind_index
from .policy import TenantPolicy

ENGINE_VERSION = "nexus-evidence-0.1.0"

_ETYPE = {"person": "individual", "organisation": "entity"}


def _year(v: str) -> int:
    return int(v[:4])


def compare_dob(subject_dob: str | None, refs: list) -> tuple[Agreement, str, int]:
    if not subject_dob or not refs:
        return Agreement.UNKNOWN, "date of birth missing on one side (unknown, not a disagreement)", 0
    best = None
    for r in refs:
        sy, ry = _year(subject_dob), _year(r.value)
        if len(subject_dob) == 10 and r.precision == "day" and subject_dob == r.value:
            cand = (Agreement.AGREE, f"exact date of birth {r.value} agrees", 3)
        elif sy == ry and (len(subject_dob) == 4 or r.precision == "year"):
            cand = (Agreement.PARTIAL, f"birth year {ry} agrees (only the year can be compared)", 1)
        elif (len(subject_dob) == 10 and r.precision == "day" and sy == ry
              and subject_dob[5:7] == r.value[8:10] and subject_dob[8:10] == r.value[5:7]):
            cand = (Agreement.PARTIAL, f"day and month look swapped ({subject_dob} vs {r.value}); likely a DD/MM versus MM/DD format difference", 1)
        elif sy == ry:
            cand = (Agreement.CONTRADICT, f"same birth year {ry}, different day ({subject_dob} vs {r.value}); possible data error", -2)
        elif abs(sy - ry) == 1:
            cand = (Agreement.CONTRADICT, f"birth years one apart ({sy} vs {ry}); possible data error", -2)
        else:
            cand = (Agreement.CONTRADICT, f"birth dates clearly differ ({subject_dob} vs {r.value})", -4)
        if best is None or cand[2] > best[2]:
            best = cand
    return best


def compare_nationality(subject_nat: str | None, refs: list[str]) -> tuple[Agreement, str, int]:
    if not subject_nat or not refs:
        return Agreement.UNKNOWN, "nationality missing on one side (unknown)", 0
    if subject_nat.upper() in {n.upper() for n in refs}:
        return Agreement.AGREE, f"nationality {subject_nat} agrees", 1
    return Agreement.CONTRADICT, f"nationality differs ({subject_nat} vs {', '.join(refs)}); weak evidence, dual nationality is common", -1


def compare_identifiers(subject_ids: list[dict], records: list[SourceRecord], tenant_key: bytes) -> list[tuple[str, Agreement, str, int, bool]]:
    out = []
    ref_ids = [i for r in records for i in r.identifiers]
    for sid in subject_ids:
        same_kind = [i for i in ref_ids if i.type == sid["type"] and i.issuer.upper() == sid["issuer"].upper()]
        attr = f"identifier:{sid['type']}"
        if not same_kind:
            out.append((attr, Agreement.NOT_COMPARABLE,
                        f"{sid['type']} ({sid['issuer'] or '-'}) {sid['masked']}: the listing has no identifier of this type/issuer", 0, False))
            continue
        hit = any(blind_index(tenant_key, i.type, i.issuer, i.value) == sid["bidx"] for i in same_kind)
        verified = bool(sid.get("verified"))
        if hit:
            out.append((attr, Agreement.AGREE, f"{sid['type']} {sid['masked']} equals the listed {sid['type']}"
                        + (" (verified)" if verified else " (not verified)"), 5 if verified else 2, verified))
        else:
            pts = (-3 if sid["type"] == "passport" else -5) if verified else -1
            note = "; passports are renewed, so an older passport may still belong to the same person" if sid["type"] == "passport" else ""
            out.append((attr, Agreement.CONTRADICT, f"{sid['type']} {sid['masked']} differs from the listed {sid['type']}"
                        + (" (verified)" if verified else " (not verified)") + note, pts, verified))
    return out


def evaluate(subject: dict, tagged: list[tuple[str, SourceRecord]], snapshot_versions: dict[str, str],
             policy: TenantPolicy, tenant_key: bytes) -> Candidate | None:
    """subject: name, entity_type, dob, dob_verified, nationality, identifiers[{type, issuer, masked, bidx, verified}]"""
    etype = _ETYPE.get(subject["entity_type"], "individual")
    records = [r for _, r in tagged]
    best = None
    for rec in records:
        for n in rec.names:
            cmp = compare_names(subject["name"], n.full, etype)
            if best is None or cmp.score > best[0].score:
                best = (cmp, n.full)
    cmp, matched = best
    if cmp.score < policy.retrieval_threshold:
        return None

    feats: list[EvidenceFeature] = []

    def add(attr, agr, detail, pts):
        feats.append(EvidenceFeature(id=f"E{len(feats) + 1}", attribute=attr, agreement=agr, detail=detail, points=pts))

    name_pts = 2 if cmp.score >= 97 else 1 if cmp.score >= policy.strong_name_threshold else 0
    add("name", Agreement.AGREE if cmp.score >= policy.strong_name_threshold else Agreement.PARTIAL,
        f"name similarity {cmp.score:.0f}/100 with '{matched}' ({', '.join(cmp.codes) or 'no variant codes'}); similarity is not identity",
        name_pts)
    dob_refs = [d for r in records for d in r.dobs]
    a, d, p = compare_dob(subject.get("dob"), dob_refs)
    add("dob", a, d + (" [customer DOB verified]" if subject.get("dob_verified") and subject.get("dob") else ""), p)
    a, d, p = compare_nationality(subject.get("nationality"), sorted({n for r in records for n in r.nationalities}))
    add("nationality", a, d, p)
    id_results = compare_identifiers(subject.get("identifiers", []), records, tenant_key)
    for attr, a, d, p, _v in id_results:
        add(attr, a, d, p)

    non_name = feats[1:]
    corroborating = [f for f in non_name if f.agreement in (Agreement.AGREE, Agreement.PARTIAL)]
    contradicting = [f for f in non_name if f.agreement == Agreement.CONTRADICT]
    strong_contra = [f for f in contradicting if f.points <= -3]
    id_agree = [r for r in id_results if r[1] == Agreement.AGREE]
    id_agree_verified = [r for r in id_agree if r[4]]
    dob_feat = feats[1]
    nat_feat = feats[2]

    if id_agree_verified and not strong_contra:
        state, why = CandidateState.STRONG_MATCH_PENDING_REVIEW, "a verified identifier agrees and nothing strongly contradicts"
    elif strong_contra and not id_agree:
        state, why = CandidateState.LIKELY_DIFFERENT_PERSON, "strong contradicting evidence: " + ", ".join(f.id for f in strong_contra)
    elif (cmp.score >= policy.strong_name_threshold and dob_feat.agreement == Agreement.AGREE
          and (nat_feat.agreement == Agreement.AGREE or id_agree) and not contradicting):
        state, why = CandidateState.STRONG_MATCH_PENDING_REVIEW, "strong name, exact date of birth and a second attribute agree"
    elif not corroborating and not contradicting:
        state, why = CandidateState.INSUFFICIENT_INFORMATION, "name only: no other attribute could be compared"
    else:
        state, why = CandidateState.POTENTIAL_MATCH, "mixed or partial evidence: needs a human"

    views = []
    for authority, r in tagged:
        views.append(DesignationView(
            authority=authority, source_ref=r.source_ref, programme=r.programme, status=r.status,
            listed_on=r.listed_on, delisted_on=r.delisted_on,
            applicable=(r.status in APPLICABLE_STATES and authority in policy.authorities() and r.category in policy.categories),
            snapshot_version=snapshot_versions.get(authority, "?"), category=r.category))

    cand = Candidate(entity_ref=records[0].entity_ref, matched_name=matched, name_similarity=round(cmp.score, 1),
                     name_codes=cmp.codes, identity_evidence_score=sum(f.points for f in feats), state=state,
                     state_reason=why, evidence=feats, designations=views,
                     alertable=any(v.applicable for v in views))

    # Policy-approved discount: only on VERIFIED contradicting evidence, never on the name.
    if policy.auto_discount_on_contradiction and state == CandidateState.LIKELY_DIFFERENT_PERSON and cand.alertable:
        verified_contra = [r for r in id_results if r[1] == Agreement.CONTRADICT and r[4] and r[3] <= -5]
        dob_verified_contra = subject.get("dob_verified") and dob_feat.agreement == Agreement.CONTRADICT and dob_feat.points <= -4
        if verified_contra or dob_verified_contra:
            cand.auto_decision = Decision.FALSE_POSITIVE
            cand.auto_decision_reason = (f"policy {policy.version()}: verified contradicting evidence "
                                         + ("(identifier)" if verified_contra else f"({dob_feat.id}: verified DOB)"))
            cand.alertable = False
    return cand
