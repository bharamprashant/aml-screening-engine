# AML Nexus: interview guide for Prashant (CPO interview with Luisa Stock, Verified)

Use this to explain what you built, why every choice was made, and where it is honest to say "not yet". Short answers first; depth below.

## 0. The 60-second pitch
"I built a working AML screening system to understand the problem Verified solves, not just to talk about it. It downloads the official UN, EU and US OFAC sanctions lists every day, stores every change as a versioned snapshot, and screens a name against about 25,000 real records. It tolerates typos, spelling variants and other scripts, explains every match with a reason code, combines name, date of birth, nationality and ID evidence, and routes strong hits to two reviewers with a tamper-evident audit trail. It runs entirely on free tiers, so I could ship and measure it. I also measured where it fails and wrote that down."
Live: https://aml-nexus.onrender.com (first load may take 30-60 s, free tier sleeps). Code: github.com/bharamprashant/aml-screening-engine.

## 1. Why I built it (the PM reasoning)
- Verified's problem is trust at the point of onboarding: catch real risk without drowning analysts. That is a precision/recall trade-off, so I built the thing that makes the trade-off visible.
- A PM who has measured a false-positive rate speaks differently from one who has read about it.
- Constraint I chose: zero cost, no real customer data. That forced honest, public data and a design that anyone can reproduce.

## 2. What it does, end to end
1. **Ingest** official lists (UN consolidated XML, EU Financial Sanctions File, OFAC SDN) via adapters, one per source because every list has a different format and identifier scheme.
2. **Store** as immutable snapshots plus per-record versions with checksums. If a record is unchanged, it is marked UNCHANGED and nothing new is written. Changes create a new version; removed records get a tombstone (we never delete on absence alone, because a failed download must not look like a delisting). A broken file is quarantined and the last good snapshot stays live.
3. **Screen** a name (and optional DOB, nationality, ID) against the current snapshot.
4. **Explain** with reason codes and an evidence summary.
5. **Review**: maker-checker, scoped suppressions (an analyst can say "this person is not that listed person" for a time), replay (re-run old screenings against a new list version), list-change monitoring (alerts when a list update affects an existing customer).
6. **Audit**: hash-chained log.
Important honesty rule from the design: if any required source failed, the answer is "incomplete", never "no match".

## 3. Technology choices and why
| Choice | Why this, and the alternative |
|---|---|
| Python | Strong text/ML ecosystem, fast to build and test; alternative Java/Go would be faster at runtime but slower to iterate. |
| FastAPI + Pydantic | Typed requests, automatic API docs, easy validation of hostile input. |
| SQLAlchemy 2 | One code path for SQLite (local, tests) and Postgres (hosted). |
| Postgres on Neon (free) | Real relational DB with transactions for audit and versions; Neon free needs no card. |
| Render free web service | Simple deploy from GitHub; trade-off: sleeps after 15 min, so a GitHub Action pings it every 10 minutes in the day. |
| GitHub Actions | Free scheduler and CI: daily list update, tests on every push, CodeQL scanning, real-list validation. |
| `anyascii`, `defusedxml`, `pycountry` | Transliteration of scripts, safe XML parsing (official lists are untrusted input), country normalisation. |
| In-memory index | 25k records fit in a few hundred MB; an external search engine (Elasticsearch/OpenSearch) is the right step at millions of records or many tenants, but is a cost and complexity I did not need to prove the logic. |
Why not an LLM for matching: not explainable, not deterministic, not auditable. An LLM is used only as an "Assist" summariser behind a validator and never decides.

## 4. How the search works (the part to rehearse)
Full detail: `docs/SEARCH_AND_EVALUATION.md`. Say it in four steps:
1. **Clean** both names the same way (case, accents, scripts, titles, legal forms).
2. **Shortlist** with cheap index keys (spelling skeleton, prefix, consonants, sound) so we only score a few hundred of 25,000 names. Typical time 1-4 ms.
3. **Score** with tiers: exact, initials, known name equivalents (Mohammed/Muhammad), same transliteration, same consonants, sounds-alike, one or two typos, and penalties for extra or missing parts. Combination: each name part is matched to its best partner, the scores are averaged, and then penalised for leftovers.
4. **Check evidence**: DOB, nationality, ID. A contradicting DOB lowers risk; a matching one raises it; a missing one stays "unknown", not "ok".
"Fuzzy" means tolerant of difference, but tolerance is bounded: length guards and consonant checks stop "Tran" matching "Tranhoa" or "Yi Wang" matching "Wang Yi" wrongly.

## 5. Data sources and the incremental update story
- UN Security Council consolidated list (public), EU FSF (reuse terms to be confirmed on the primary page; download token), OFAC SDN (public domain, US Treasury).
- Not included yet: UK OFSI, PEP data (needs a licensed provider), adverse media. Say so.
- Daily GitHub Action fetches, hashes, compares to last snapshot, writes only changes. Storage grows by changes, not by full copies. Real sizes: UN 1,008, EU 6,303, OFAC 17,718 records.

## 6. Security (they will like this)
HMAC blind indexes for IDs, hash-chained audit, no query logging on the public sandbox, rate limiting, input caps, CSP and security headers, CodeQL, XML hardening, secrets only in platform stores. Detail in `docs/SEARCH_AND_EVALUATION.md` section 4. Gate: no real customer data until legal and privacy review.

## 7. Evidence you can quote (with the caveat attached)
- Tests: 150 passed locally; CI runs them on every push. Fraud Hunter and the end-to-end overview: see docs/FRAUD_HUNTER.md and docs/SYSTEM_KNOWLEDGE_END_TO_END.md.
- Self-retrieval on real lists (4 Dec run): UN/EU/OFAC 200/200 each.
- Name-variant sets: dev 1484/1484 (tuned against), hold-out 1 134/134 (used for tuning), hold-out 2 97/100 on a fresh set (first run was 91%). False alerts: 1/95, 1/83, 0/70.
- Real-list damage test (typos, reversed order, other script): see `docs/evidence/` once the latest run is committed.
- Always say: "same author, public data, a design check not a benchmark."

## 8. Honest gaps (say these before they ask)
- Common names produce false positives ("Mohammed Ali" vs long Arabic names) until frequency weighting is added.
- Translations of organisation names, nicknames, Chinese dialect variants, Wade-Giles, German-spelled Slavic names.
- Free tier cold start; no SLA; single region.
- No PEP/adverse-media data; no real customers; not a certified product.

## 9. What I would do in the first 90 days at Verified
Measure current false-positive rate by segment and country; build a labelled hold-out from analyst decisions; add frequency weighting and per-region name rules; set thresholds per risk segment with approval; report precision/recall monthly to compliance.

## 10. Likely questions and answers
- **Why not buy a vendor?** Buying is often right; I built it to understand the trade-offs and to specify well what to buy or build.
- **How do you know it is good?** Labelled sets, hold-out discipline, real-list damage tests, CI gates; and I report failures.
- **How do you handle a 99% recall demand?** Recall at what false-positive cost? I show the curve and let compliance choose the threshold.
- **GDPR?** Public list data only; sandbox stores nothing; real data needs DPIA, retention rules, tenant isolation (RLS planned).
- **Explainability for regulators?** Reason codes on every match; deterministic; replay reproduces old decisions.
- **Scale?** Index is memory-bound; move to a search engine or partitioned index beyond ~1M records; measured 25k at median 1 ms.
- **Delisting?** Removed from a list only on confirmed absence in a good snapshot, with tombstone and history; failure never implies removal.
- **What would you not claim?** Production readiness, certification, or a benchmark.
