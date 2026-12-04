# Demo script (10–15 minutes)

**Plain English:** a walk-through you can rehearse. Every customer is fictional, and the lists in steps 1–7 are synthetic. Step 8 uses the real UN/EU/OFAC lists if you loaded them. Say what is built and what is not.

## Setup (once)
```bash
make install
make dev            # fresh demo DB + server on http://127.0.0.1:8000
```
Sign in as `demo-nordbank-anna` (analyst). Keep a second browser profile signed in as `demo-nordbank-bilal` (reviewer).

## 1. The problem (1 min)
"FI tested 19 Swedish banks' sanctions screening in 2024. No bank's system caught every listed name in the test. The cost on the other side is false alerts. So the product question is: how do you catch more true hits **and** clear namesakes, and show your reasoning to the analyst, the client and the auditor?"

## 2. Same name, different person (3 min)
Screen a customer: `C1`, **Samir Example**, DOB `1979-05-12`, nationality `SY`, passport SY `N0012345`, verified.
→ **STRONG_MATCH_PENDING_REVIEW**. Show E1–E4: name, DOB, nationality and passport all agree. Designations D1–D3: UN, EU, PEP.

Screen `C2`, **Samir Example**, DOB `1994-02-03`, DOB verified, nationality `SE`.
→ Same name similarity (100), but **LIKELY_DIFFERENT_PERSON**: DOB clearly differs (E2, −4).
"A 100% string match is not 100% identity. This bank's policy still sends it to a person. The lender tenant's policy closes it automatically, but only because the contradicting DOB was *verified*. Name alone never decides."

Screen `C3`, **Sameer Example**, nothing else.
→ Retrieved despite the spelling, **INSUFFICIENT_INFORMATION**. Assist **abstains**: "only the name could be compared".

## 3. Review with four eyes and Assist (3 min)
Open the C1 case. Read the Assist summary: every sentence cites E/D IDs, and it suggests a next step but has no decision button.
Record CONFIRMED_MATCH as Anna → **PENDING_SECOND_REVIEW**. Try again as Anna → refused. Switch to Bilal (reviewer) → confirm → **CLOSED**.
Open the C2 case, FALSE_POSITIVE with a reason → this creates a scoped suppression. Re-screen C2 → no alert, the result shows "suppressed by …". Change C2's nationality → the alert comes back (the suppression lapsed).

## 4. Delisting in one authority only (2 min)
Load the EU delisting snapshot (admin):
```bash
curl -s -X POST localhost:8000/v1/admin/snapshots -H 'X-API-Key: demo-nordbank-admin' -H 'content-type: application/json' \
  -d "$(.venv/bin/python -c 'from nexus.fixtures import eu_v2_delisting; print(eu_v2_delisting().model_dump_json())')"
```
→ EU record DELISTED; **UN stays ACTIVE and visible**; a **LIST_CHANGE** review task opens for C1. "Nothing is released or closed automatically."
Then load a broken download (`eu_v2_truncated`) → **QUARANTINED**, nobody delisted.

## 5. Provider outage, no false clearance (1 min)
```bash
curl -s -X POST localhost:8000/v1/admin/sources/MOCK-PEP/availability -H 'X-API-Key: demo-nordbank-admin' \
  -H 'content-type: application/json' -d '{"available": false, "note": "demo outage"}'
```
Screen **Anna Andersson** → **SCREENING_INCOMPLETE**, not NO_MATCH_FOUND. The dashboard shows MOCK-PEP as SOURCE_UNAVAILABLE.

## 6. Replay and audit (1 min)
`POST /v1/screenings/{C1 id}/replay` → `identical: true` with the original snapshots, even after the EU delisting.
Sign in as `demo-nordbank-olof` (auditor) → Audit trail → "chain intact".

## 7. Numbers (1 min)
`make eval` (synthetic gold set, engine): exact match 25% recall; whole-name fuzzy 96% recall with 24 false alerts; the engine 100% with 3 false alerts on the lender policy. Same author wrote the data and the engine, so these are design checks, not a benchmark.
Real lists: the latest `real-lists` CI run (parse counts, self-retrieval and latency on the live UN/EU/OFAC files).

## 8. What is not built (1 min)
Postgres row-level security, OIDC, retention/deletion jobs, KYB/UBO graph, adverse media, transaction monitoring, payment screening, goAML draft export, the UK list adapter, LLM back end for Assist, independent eval set. "Here is what I would do first at Verified, and why."
