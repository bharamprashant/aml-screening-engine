# AML Nexus: end-to-end system knowledge (for the Verified CPO interview)

**Who this is for:** Prashant, to explain and defend the whole system from memory: what it is, how every part works, how it runs, which vendors and platforms sit under it, what is proven, and what is not. Status as of 6 Dec 2026. Live: https://aml-nexus.onrender.com. Code: github.com/bharamprashant/aml-screening-engine.

How to use it: read sections 1 and 2 until you can say them without notes. Sections 3 to 9 are reference you can open when asked "how does X work?". Section 14 is the demo script. Section 15 is Q&A. Section 13 lists the gaps; say them before they ask.

---
## 1. The 60-second story
"Verified onboards customers with BankID and checks them against sanctions, PEP and company registers. I wanted to understand the hard part of that, so I built AML Nexus. It downloads the official UN, EU and US sanctions lists every day, keeps every change as a versioned snapshot, and screens a name with typo, sound-alike and other-script tolerance. Each answer carries reasons an analyst can read. A second module, Fraud Hunter, links applications that share phone, bank account, device or company details, the way fraud bureaus do, but stores only keyed hashes. Everything runs on free tiers, uses only public data, and I measured it on the real lists. I will tell you where it is strong, where it is not, and what I would do next at Verified."

**Why a PM built it:** the product problem is a trade-off between missing a true hit and drowning analysts in false alerts. A PM who has measured that trade-off on real data can specify, buy, or build with better judgement.

## 2. The system on one page
```
 Official lists (UN, EU FSF, OFAC)         Customer apps / analysts
        |  daily GitHub Action                      |  API key or UI login
        v                                           v
  Adapters (un/eu/ofac)  ------>  FastAPI app (nexus.api) on Render
        |                         |  security middleware: headers, rate limit, size caps
        v                         |
  Snapshots + record versions     +-- Screening: normalise -> shortlist -> score -> evidence -> state
  (Postgres on Neon)              +-- Cases: maker-checker review, suppressions, list-change tasks
        ^                         +-- Fraud Hunter: normalise -> blind-index -> link analysis -> referral
        |                         +-- Audit: hash-chained events, replay
  Audit chain, tenants, keys      +-- Public Try-it and Fraud demo: stateless, rate limited
```
Two code packages: `amlscreen/` (the matching engine, pure Python, no database) and `nexus/` (the product around it: API, database, tenants, review, monitoring, fraud). About 5,000 lines of Python plus tests. 150 tests pass.

## 3. Product capabilities (what you can show)
| Capability | Where | One-line explanation |
|---|---|---|
| Sanctions screening | `POST /v1/screenings`, `/ui/screen`, `/try` | Name (+ DOB, nationality, ID) against UN, EU, OFAC |
| Typo, sound, script tolerance | `amlscreen/normalize.py`, `phonetic.py`, `similarity.py`, `matcher.py` | See section 5 |
| Three result axes | `nexus/domain.py` | Name similarity, identity evidence, process state are separate; never one opaque score |
| Honest incompleteness | `nexus/screening.py` | If a required source failed the result is SCREENING_INCOMPLETE, never "no match" |
| Maker-checker | `nexus/cases.py` | Two people to confirm a match; the same person cannot do both |
| Scoped suppressions | `nexus/cases.py` | "Not that person" holds until the evidence changes, then lapses |
| List-change monitoring | `nexus/monitoring.py` | A new or changed list entry re-checks existing customers and opens review tasks |
| Replay | `POST /v1/screenings/{id}/replay` | Re-run an old screening on the old snapshots and show it is identical |
| Audit | `nexus/audit.py` | Each event hashes the previous one; the auditor page shows "chain intact" |
| Assist | `nexus/assist.py` | Summaries that cite evidence IDs and abstain when only the name is known; cannot decide |
| Evidence points | `nexus/evidence.py` | DOB, nationality, ID, country risk (EU high-risk list in `nexus/reference.py`) |
| Fraud Hunter | `nexus/fraud*.py` | See section 6 |
| Multilingual UI | `nexus/i18n.py` | Swedish and English |

## 4. Data model (Postgres, SQLAlchemy models in `nexus/db.py`)
- **Source / Snapshot / RecordVersion**: a source (UN, EU, OFAC) has snapshots; each record has versions with a checksum; unchanged records create nothing; removal creates a tombstone only after a good snapshot confirms absence. A truncated download is QUARANTINED and nobody is delisted.
- **Tenant / ApiKey / User**: each customer organisation has a policy (thresholds, required sources, auto-discount rules) and role-based keys (analyst, reviewer, mlro, auditor, admin). Keys are stored hashed.
- **Screening / Alert / Case / Decision / Suppression**: the review workflow.
- **AuditEvent**: hash-chained.
- **FraudApplication / FraudGroupMember / FraudMarker**: identifiers stored only as blind indexes (section 6).
- **Why immutable snapshots:** you must be able to say what the list looked like when a decision was made (ADR 0003).

## 5. How name search works (rehearse this)
Detail: `docs/SEARCH_AND_EVALUATION.md`.
1. **Normalise** both names identically: fold case and accents, transliterate scripts with anyascii (Arabic, Cyrillic, Chinese to Latin), strip titles and legal forms (Mr, Dr, Ltd, AB), split particles.
2. **Shortlist** with cheap index keys: transliteration skeleton, prefix, consonant key, sound key, token map, half-word typo map. Capped at 2,000 candidates and 12 query tokens so hostile input cannot make it slow.
3. **Score** each candidate through tiers: exact, initials, known name equivalents (Mohammed/Muhammad, 0.90), same transliteration key (0.90), particle join (0.92), unvowelled (0.88), coarse sound (0.86), then Damerau-Levenshtein and Jaro-Winkler floors, with a length guard (0.72) and penalties for missing or unmatched name parts. Reason codes are attached (EXACT, TRANSLIT_VARIANT, FUZZY_SPELLING, MISSING_TOKEN, ...; list in `docs/MATCH_CODES.md`).
4. **Evidence** decides what the score means: matching DOB raises risk, a verified contradicting DOB lowers it, a missing DOB stays "unknown".
5. **State**: STRONG_MATCH_PENDING_REVIEW, POTENTIAL_MATCH, LIKELY_DIFFERENT_PERSON, INSUFFICIENT_INFORMATION, NO_MATCH_FOUND, SCREENING_INCOMPLETE. Tenant policy decides thresholds (retrieval 75, strong 90 in the demo bank).
**Why not an LLM for matching:** not deterministic, not explainable, not auditable. **Why not Elasticsearch:** 25k records fit in memory; a search engine is the step at millions of records or many tenants.
**Performance:** pure functions are cached with `lru_cache`; profiling showed about 7x speed-up on a 17k synthetic list. A regression (2-3x slower on real lists) was caught by the real-list job and fixed.

## 6. Fraud Hunter (summary; full detail in `docs/FRAUD_HUNTER.md`)
- **Idea:** AML asks "is this person listed?". Fraud Hunter asks "is this applicant connected to applications already known as fraud?".
- **Privacy:** phone, email, address, IBAN, device, company, director names are normalised then stored only as per-tenant HMAC blind indexes. A test dumps the raw database and asserts no input string is present.
- **Scoring:** shared identifier weights (IBAN 45, device 35, phone 25, email 25, director 15, address 12, company 10, IP 5); damping for common identifiers (registered-agent address) unless a holder is confirmed fraud; household softening by shared surname; a ring walk of depth 2; velocity (24 h); risk signals (disposable email, EU high-risk country, company under 180 days, sanctions outcome). Bands: HIGH ≥ 70, MEDIUM ≥ 40, LOW ≥ 15, CLEAR.
- **Shared markers:** closed groups with their own key, reason codes, 36-month expiry, dispute and resolve flow, contributor hidden from other members. Needs a lawful basis and DPIA before real use.
- **Output:** a referral to a human, never an automatic decline.
- **Evidence:** synthetic population written by me. Later ring members found 85 to 88%; benign false alerts 0 to 0.9%; first member of a ring 0%. Design check only.

## 7. Security and privacy (they will probe this)
| Control | Detail |
|---|---|
| Secrets | `NEXUS_MASTER_KEY` and `NEXUS_DATABASE_URL` only in Render and GitHub secret stores; never in the repo |
| Blind indexes | per-tenant HMAC keys derived from the master key; identifiers searchable without being readable |
| Audit | hash chain; tamper shows as "chain broken" |
| Public sandbox | `/try`, `/fraud-demo`, `/v1/sandbox/*`: stores and logs nothing; 10 requests per minute per client |
| Headers | CSP, X-Frame-Options, no-referrer, etc. in `nexus/security.py` |
| Input | size caps, token caps, field length limits (Pydantic) |
| Untrusted files | `defusedxml` for the official XML lists |
| Static analysis | CodeQL workflow; dependency pinning in requirements |
| Access | role-based API keys; maker-checker; tenant isolation tested |
| Data | no real personal data anywhere; real customer data is a stop-gate |
Planned, not built: Postgres row-level security, OIDC single sign-on, retention and deletion jobs, key revocation CLI.

## 8. Evidence you can quote (always with the caveat)
- Tests: 150 passed locally; CI runs them on every push.
- Name sets: dev 1,484/1,484 (tuned against), hold-out 1 134/134 (used for tuning), hold-out 2 97/100 on a fresh set (first run 91%). False alerts 1/95, 1/83, 0/70.
- Real lists (CI `real-lists`, 6 Dec): self-retrieval 200/200 on UN, EU, OFAC. Median/p95 latency: UN 73/245 ms, EU 145/368 ms, OFAC 119/476 ms. Damage test (100 each): typos, transposition, reversed order 100%; dropped middle name 97 to 99%; native script 100% on UN and EU.
- Record counts: UN 1,008; EU 6,303; OFAC 17,718.
- Memory: validator process peaked at 601 MB (all lists in one process, includes parsing); app-only steady state under 363 MB on a 25k synthetic list. **Verify on Render after deploy.**
- Fraud: see section 6.
- Say every time: "public data, same author, a design check, not a benchmark."

## 9. Operations (how it runs day to day)
**Hosting (all free):**
| Part | Vendor | Why chosen | Limit and alternative |
|---|---|---|---|
| App | Render free web service, Frankfurt | Deploy from GitHub, no card | Sleeps after 15 minutes; alternative Fly.io, Railway, Cloud Run |
| Database | Neon Postgres free | Real Postgres, no card | Storage cap; alternative Supabase, RDS |
| Scheduler and CI | GitHub Actions | Free for public repos | Cron can lag a few minutes |
| Keepalive | `keepalive.yml`, every 10 minutes from about 06:00 to 23:00 Stockholm | Avoids cold starts in working hours | A workaround, not an SLA |
| Scanning | CodeQL | Free for public repos | |

**Workflows (`.github/workflows`):** `ci` (tests and eval gates on every push), `codeql`, `lists-update` (daily 04:23 UTC: fetch, hash, compare, write changes only, log counts only), `real-lists` (real-data validation), `keepalive`.
**Deploy:** push to `main` -> Render `autoDeploy`; or press Manual Deploy for a given commit. Config in `render.yaml`; steps in `docs/DEPLOYMENT.md`. Local: `make install`, `make dev`, demo keys `demo-<tenant>-<user>` (tenants nordbank, lendr; users anna analyst, bilal reviewer, maja mlro, olof auditor, admin).
**Hosted mode:** `NEXUS_DEMO=0` so every key is random; `NEXUS_PUBLIC=1` turns on Try-it with a nightly-reset playground.
**Storage growth:** only changes are stored; unchanged records cost nothing.
**Runbooks:**
- *Site slow on first load:* free tier waking up; wait 30 to 60 s.
- *List update failed:* check the `lists-update` run log; the previous snapshot stays current; the system reports the source as not fresh; nothing is delisted.
- *Source down:* admin marks it unavailable; screenings return SCREENING_INCOMPLETE.
- *Bad download:* snapshot QUARANTINED; no delisting.
- *Suspected key leak:* rotate the key in the database (revocation CLI is on the roadmap), rotate `NEXUS_MASTER_KEY` only with a re-index plan (blind indexes change).
- *Memory alarm on Render:* the index is memory-bound; reduce sources or move to a paid plan.
**Monitoring today:** `/health`, Actions run history, Render logs. Not built: alerting, SLOs, tracing.

## 10. Data sources and vendors (the vendor-wise map)
**What Verified says it uses** (from its public material): Dow Jones via Pliance for sanctions, PEP and relatives and close associates, special-interest persons; EC consolidated list; UN Security Council list; Finnish Freeze List; EU High-Risk Third Countries list; Valu8 for company and financial data from Bolagsverket and Skatteverket (SE), PRH (FI), Brreg (NO), the Danish registry, and for beneficial owners in SE and FI; T-rank for the Norwegian ownership map; BankID, Finnish bank eIDs, Mobile ID and Touchsign for authentication.

| Need | Verified's source | Open to me? | What I did |
|---|---|---|---|
| UN list | UN SC | Yes | Built adapter |
| EU list | EC FSF | Yes (token; reuse terms to confirm) | Built adapter |
| OFAC | not named | Yes, public domain | Built adapter (extra) |
| EU high-risk countries | EU list | Yes | `nexus/reference.py`, 26 countries as of 29 Jan 2026 from a secondary source; **re-check EUR-Lex** |
| Finnish freeze list | NBI | Yes, check machine-readable form | Not built |
| Brreg (NO) | Valu8/T-rank | Yes, free, NLOD licence | Not built |
| PRH (FI) | Valu8 | Yes, free, CC BY 4.0 | Not built |
| Bolagsverket (SE) | Valu8 | Free datasets, needs free account | Not built; needs your account |
| Riksdag members (PEP level 1) | Dow Jones | Partial, public | Not built |
| Dow Jones PEP/RCA/SIP | Pliance | No, commercial | Not used |
| UBO SE/FI | Valu8 | No, gated | Not used |
| OpenSanctions bulk | not named | CC BY-NC (non-commercial) | Not used in the product |
Detail: `docs/sources/verified-data-sources.md`.

**Bureau and fraud-vendor landscape** (`docs/research/fraud-bureaus-and-public-data.md`): Experian Hunter (application cross-matching), Cifas (UK closed-group sharing), India's RBI/DoT/MuleHunter-type mule and number lists, ThreatMetrix (device and network reputation), Socure (identity-network signals). What I took: the ideas (link analysis, velocity, closed-group markers, risk signals). What I did not: credit data (licensed), scraping personal data about private individuals (I will not, and Swedish public-data resellers sell data that needs a lawful basis). Say: "Public does not mean free to reuse for any purpose under GDPR."

**Build versus buy (how to talk about it):** buy licensed content (PEP, adverse media, UBO) because it is the data, not the code; build the matching, workflow and evidence layer where product differentiation and explainability live.

## 11. Technology choices (short form)
Python (fast to iterate, strong text libraries) · FastAPI and Pydantic (typed, validated input, automatic docs) · SQLAlchemy 2 (SQLite for tests, Postgres in production, one code path) · psycopg 3 · defusedxml · anyascii · pycountry · pytest · GitHub Actions. Decisions are recorded in `docs/decisions/0001` to `0006`.

## 12. Governance and compliance framing
- Regulatory frame: EU AML rules, Swedish AML law (penningtvättslagen), FI's expectations on screening, GDPR. I am not a lawyer; I describe, I do not advise.
- Human in the loop: no automatic clearance except a tenant policy that allows closing an alert when a *verified* contradicting fact exists; no automatic decline anywhere.
- Traceability: `docs/compliance/traceability.csv` maps requirements to code and tests.
- FI context: a 2024 FI review tested 19 Swedish banks' sanctions screening and found no bank caught every listed name; this is the market gap I aimed at. (Quote only with the source in hand.)

## 13. Honest gaps (say these first)
1. **Evidence is mine.** Same author wrote data and detector; hold-out sets were partly used for tuning (hold-out 2 is the fresh one: 97/100).
2. **Common names** create false positives until frequency weighting (IDF) is added.
3. **Organisation names across languages**, nicknames, Wade-Giles, some Slavic spellings.
4. **No PEP, adverse media, UBO, transaction monitoring.** These need licensed data or later phases.
5. **Fraud Hunter** cannot find a first-time fraudster with a clean footprint; second ring members often score only LOW; synthetic evaluation; sharing needs a legal basis.
6. **Operations:** free tier, cold start, single region, no SLA, no alerting, memory on Render still to be verified.
7. **Security roadmap:** RLS, OIDC, retention jobs, key revocation, external penetration test.
8. **EU high-risk list** came from a secondary source; confirm in EUR-Lex.
9. **Not certified, not production-ready.**

## 14. Demo script (10 to 12 minutes)
Full script: `docs/DEMO_SCRIPT.md` (local, with demo keys). On the live site:
1. **/try** (1 min): type "Mohamed Al-Rashid", then a typo, then Arabic script. Show reasons. Say: stores nothing.
2. **Same name, different person** (3 min, local): Samir Example 1979 SY matches strongly; Samir Example 1994 SE is LIKELY_DIFFERENT_PERSON; Sameer Example is INSUFFICIENT_INFORMATION and Assist abstains.
3. **Four eyes** (2 min, local): analyst confirms, reviewer finalises; the same person is refused.
4. **Delisting and outage** (2 min, local): EU delisting leaves UN active and opens a review task; MOCK-PEP outage gives SCREENING_INCOMPLETE, not "no match".
5. **Replay and audit** (1 min): replay identical; auditor sees "chain intact".
6. **/fraud-demo** (2 min): presets mule, farm, synthetic score HIGH with reasons; family and registered-agent stay CLEAR; "risky" is LOW (EDD indicator). Say: output is a referral, and first-seen fraud is invisible.
7. **Numbers and gaps** (1 min): section 8 and 13.
Cold start: open the site five minutes before.

## 15. Likely questions
- **Why not buy a vendor?** Buying content is right; I built the layer around it to learn the trade-offs and to specify well.
- **How do you know it is good?** Labelled sets, a fresh hold-out, real-list damage tests, CI gates; and I report failures (91% first run).
- **A client demands 99% recall.** Recall at what false-alert cost? I show the curve; compliance picks the threshold per segment, with approval.
- **GDPR?** Lists are public; sandbox stores nothing; fraud identifiers are blind indexes; real data needs DPIA, retention, tenant isolation (RLS).
- **Explainability?** Deterministic, reason codes, evidence IDs, replay.
- **Scale?** Memory-bound index; beyond about a million records or many tenants, move to a search engine or partitioned index.
- **Why separate fraud from AML?** Different question, different data, different legal basis; they share infrastructure and a referral workflow.
- **Would you share fraud data between banks?** Only inside a governed group with a legal basis, dispute rights and expiry. Technically ready, legally not cleared.
- **What would you do in 90 days at Verified?** Measure false-positive rate by segment and country; build a labelled hold-out from analyst decisions; add frequency weighting and per-region name rules; set thresholds per risk segment with approval; add Nordic registry lookups (Brreg, PRH, Bolagsverket); report precision weekly.
- **What would you not claim?** Production readiness, certification, a benchmark, or that I know how Verified's internals work.

## 16. Roadmap (priority order)
1. Verify memory and speed on Render; refresh evidence. 2. Nordic company lookups (Brreg, PRH, then Bolagsverket). 3. Frequency weighting. 4. Finnish freeze list and Riksdag PEP seed. 5. RLS, OIDC, retention. 6. UK OFSI list. 7. Fraud calibration on labelled partner data. 8. Alerting and monitoring.

## 17. Document map
`README.md`, `PROJECT_STATE.md`, `CHANGELOG.md`, `docs/INTERVIEW_GUIDE.md`, `docs/SEARCH_AND_EVALUATION.md`, `docs/FRAUD_HUNTER.md`, `docs/DEPLOYMENT.md`, `docs/DEMO_SCRIPT.md`, `docs/GOVERNANCE.md`, `docs/DESIGN.md`, `docs/MATCH_CODES.md`, `docs/PUBLIC_USE.md`, `docs/sources/verified-data-sources.md`, `docs/research/fraud-bureaus-and-public-data.md`, `docs/decisions/`.
