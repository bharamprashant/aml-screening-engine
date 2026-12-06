# Fraud Hunter (module `nexus/fraud*.py`)

**Plain English:** AML screening asks "is this a listed person?". Fraud Hunter asks a different question: "is this applicant connected to applications we already know are fraudulent?". It looks at *what the applicant has in common with others* (phone, email, bank account, device, address, company, directors), not at who they say they are. The result is a **referral for a human**, never an automatic decline.

Status: working prototype, 0.1. Synthetic data only. No real personal data may be used until the legal gates in section 9 are cleared.

## 1. Why it exists (the idea behind it)
Fraud bureaus and fraud networks work the same way at the core:
- **Experian Hunter** (India and UK): compares each new application with a pool of earlier applications to find reused or contradictory details.
- **Cifas** (UK): members share confirmed-fraud records in a closed, governed group.
- **India (RBI / DoT / MuleHunter-type tools)**: shared lists of mule accounts and misused numbers.
- **ThreatMetrix / Socure**: device and network reputation, identity-network signals.

Fraud Hunter borrows the mechanics that need no licensed data: **link analysis**, **velocity**, **a closed-group shared marker list with governance**, and **risk signals**. It does not borrow credit data, which is licensed. Details and sources: `docs/research/fraud-bureaus-and-public-data.md`.

## 2. What goes in
Per application: phone, email, address, IBAN, device id, IP, company number, directors (names), country, company age, and optionally the result of name screening. Only the **last word of a name** is used, to tell a household from a ring.

## 3. Privacy design (the part to explain well)
- Every identifier is **normalised** (phone to digits, email without dots/plus tags, address without flat number, IBAN checksum-validated) and then stored **only as an HMAC blind index** keyed per tenant. The database holds no names, no phone numbers, no emails, no IBANs, no addresses. A test dumps the raw database file and asserts none of the input strings appear.
- A tenant can only see its own book. Tenant isolation is tested.
- Shared markers use a **different key per group**, so a marker is readable only inside that group.
- A tenant that sees a marker hit learns the **reason** (for example MULE_ACCOUNT), not who contributed it.

## 4. How scoring works
1. Normalise and hash. 2. Look up each hashed identifier in an inverted index of earlier applications. 3. Each shared identifier adds its weight: IBAN 45, device 35, phone 25, email 25, director 15, address 12, company 10, IP 5.
4. **Damping**: an identifier seen on many unrelated applications is "common" (registered-agent address, office phone, shared NAT IP) and is heavily reduced, **unless any holder is CONFIRMED_FRAUD**, in which case it is never treated as common.
5. **Household softening**: a shared address/phone with the same surname is family, not fraud.
6. **Ring walk**: breadth-first search (depth 2) over strong identifiers finds applications connected indirectly. A link to confirmed fraud via an intermediate application is a separate, smaller reason.
7. **Velocity**: several applications from one device or IP within 24 hours.
8. **Risk signals**: disposable email, EU high-risk third country (an EDD indicator, not a fraud finding), company younger than 180 days, sanctions outcome.
9. **Bands**: HIGH ≥ 70, MEDIUM ≥ 40, LOW ≥ 15, CLEAR. HIGH and MEDIUM produce action `REFER_FOR_REVIEW`, LOW `NOTE_ONLY`.

### Reason codes
`SHARED_<KIND>`, `MULTIPLE_SHARED_IDENTIFIERS`, `CONNECTED_TO_CONFIRMED_FRAUD`, `LINKED_VIA_CONFIRMED_FRAUD`, `FRAUD_RING_SUSPECTED`, `VELOCITY`, `MARKER_HIT`, `DISPOSABLE_EMAIL`, `HIGH_RISK_COUNTRY`, `YOUNG_COMPANY`, `SANCTIONS_STRONG_MATCH`, `SANCTIONS_POTENTIAL_MATCH`. Every result also lists `common_identifiers` that were damped, and a `limits` sentence.

## 5. Shared markers (the "bureau" part)
- Admin puts tenants in a **group** (`POST /v1/admin/fraud/groups/{group}/members/{tenant}`).
- A reviewer who marks an application CONFIRMED_FRAUD may **contribute** its identifiers to a group, with a reason from a fixed list.
- Markers **expire after 36 months** (env `NEXUS_MARKER_MONTHS`).
- Any member that sees a hit can **dispute** it; a disputed marker stops counting at once. Only the **contributor** can resolve the dispute (uphold or withdraw).
- Every step is in the hash-chained audit log.

## 6. API
| Route | Roles | Purpose |
|---|---|---|
| `POST /v1/fraud/assessments` | analyst, reviewer, mlro, admin | assess and store an application |
| `POST /v1/fraud/applications/{ref}/outcome` | reviewer, mlro, admin | CONFIRMED_FRAUD or CLEARED, optional contribute |
| `POST /v1/fraud/markers/{id}/dispute` | reviewer, mlro, admin | dispute a marker hit |
| `POST /v1/fraud/markers/{id}/resolve` | mlro, admin (contributor only) | uphold or withdraw |
| `POST /v1/admin/fraud/groups/{group}/members/{tenant}` | admin | group membership |
| `POST /v1/sandbox/fraud`, `GET/POST /fraud-demo` | public, rate limited | stateless demo over a fictional book; stores nothing |

## 7. Evaluation (read the caveat first)
`scripts/eval_fraud.py` builds a **synthetic** population (benign singles, families, shared tablets, registered-agent companies; fraud rings of four shapes: mule, farm, synthetic identity, chain) with `nexus/fraud_synth.py`, then processes applications **in order**, as in life: a flagged fraudster becomes confirmed, a flagged benign becomes cleared.

| Seed | Later ring members found (MEDIUM or HIGH) | Benign false alerts |
|---|---|---|
| 7 | 85.2% | 0 of 686 |
| 11 | 86.4% | 0.6% |
| 23 | 87.7% | 0.9% |
| first member of a ring | 0% | n/a |

**Caveat:** I wrote both the generator and the detector. This is a design check, not a benchmark. The honest limits: a **first-seen fraudster is invisible** to link analysis, and a second ring member often scores only LOW. The CI test gates (recall ≥ 0.75, false alerts ≤ 3%) catch regressions, they do not prove real-world accuracy.

## 8. What I would do next with real partners
Calibrate weights on a client's labelled history; add device/behavioural signals from a licensed provider; add company-registry age (Brreg, PRH, Bolagsverket) automatically; add an IDF-style weight (rare identifiers count more); measure precision on real referrals.

## 9. Gates before any real use
Lawful basis for sharing fraud markers under GDPR and Swedish law (legitimate interest is not automatic; Swedish IMY guidance and the Data Protection Act apply), a governed group with written rules, a DPIA, data-subject rights process (access, dispute, expiry), and a decision that no automated decline is taken on this score alone (GDPR Article 22). I have not done any of these; they need a legal owner.
