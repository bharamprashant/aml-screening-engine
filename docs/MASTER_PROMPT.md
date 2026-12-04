# AML Nexus: master build prompt (v2)

> **v2, 4 Dec 2026.** This rewrites the original ChatGPT prompt (v1, kept at `docs/prompts/master-prompt-v1-chatgpt.md`). Everything v1 asked for is still here. v2 adds what was missing: a working system as the goal, an honest scope line, a starting point (the existing engine), a time budget, independent evaluation, guardrails for the AI layer, rules for how the build is presented, and a definition of done for each phase. Section 0 lists every change.

---

## 0. What changed from v1, and why

| # | Missing or weak in v1 | v2 rule |
|---|---|---|
| 1 | The demo was the goal, so it could end up as slides with a thin prototype behind them | **The goal is a working AML system** that a bank's analyst could actually use on synthetic data. The demo shows the system; it does not replace it. |
| 2 | It started from scratch, ignoring the repo that already works (matching engine, eval, four-eyes review, delta re-screening, hash-chained audit, 59 tests, CI green) | **Grow from `aml-screening-engine`.** Its matcher becomes `packages/matching`, and its eval becomes the regression gate. Nothing that already works gets rewritten. |
| 3 | 18 modules, all equally important, with no line between now and later | **One cut line** (§2): screening and adjudication slice first, everything else behind it with a written reason. |
| 4 | No time budget, though the CPO interview is roughly a week away | **Time boxes per phase** (§11). Milestone M1, "demo-ready slice", is due before the Verified CPO interview. |
| 5 | Not tied to the product proposal already sent to Verified ("Verified Assist": an AI case copilot with an evidence trail) | **Assist is built as a real module** (§8.4): draft-only, cites evidence IDs, abstains when unsure, evaluated. It is the AI feature the role asks for. |
| 6 | Positioned against World-Check and Dow Jones as if it were a data vendor | **Positioned as the decision and workflow layer on top of licensed data.** Verified itself buys Dow Jones data via Pliance and registry data via Valu8/T-rank (Verified support page, updated 23 Jul 2026). The value is in orchestration, explanation, case handling and AI, not in recreating lists. |
| 7 | Nothing on how to describe authorship | **Honest narrative**: Prashant set the requirements, made the product decisions, and directed and validated the work; AI wrote most of the code under his review. The role asks for AI in your own way of working, so say so plainly. |
| 8 | The evaluation could be tuned on its own test set (the current eval was written by the engine's author) | **Split the gold set before any tuning**: a dev set (may tune) and a frozen held-out set (report only), plus slices by script and name frequency. Report n and confidence intervals. |
| 9 | Asked for about 25 long documents | **Fewer, sharper documents.** Where a document isn't written yet, a stub marked PLANNED is better than padding. Each must pass the "plain English first" rule. |
| 10 | No gate for a public demo URL | **Hosting is a stop-gate** (§1.4): synthetic data only, a banner, a rate limit, no free-text upload of real people. Needs Prashant's yes. |
| 11 | No accessibility requirement | **WCAG 2.1 AA** for the analyst UI (EU Accessibility Act context). Keyboard-only flow tested. |
| 12 | Used a real person's name as the example scenario | **Fictional names only**, everywhere, including docs and chat examples. |
| 13 | Swedish was required in the UI, with no plan behind it | **sv/en string catalogue from day one.** Swedish strings are marked "machine draft, needs native review" until reviewed. Never claim fluency. |
| 14 | Fake-looking IDs were a risk | **Personal identity numbers in fixtures come only from official test-number sets** (e.g. Skatteverket's published test personnummer; verify the source and licence before use) or are generated with invalid-by-design markers. |
| 15 | No product KPIs for the screening slice | **Five measurable KPIs** (§2.3), computed by code from the gold set and the audit log. |
| 16 | No rule for ending a session | **Every session ends** with PROJECT_STATE.md updated, tests run, the commit pushed and the actual numbers recorded. |

---

## 1. Role, mission and working rules

### 1.1 Team you act as
A cross-functional founding team: senior product manager, financial-crime compliance officer (AML/CFT, sanctions), EU/Nordic regulatory researcher, data protection officer, architect, backend and frontend engineer, entity-resolution scientist, data engineer, security engineer, QA and model validator, DevSecOps engineer, technical writer.

### 1.2 Mission
Build **AML Nexus**, an independent, runnable, API-first financial-crime compliance system, in the existing repo (`bharamprashant/aml-screening-engine`, renamed to `aml-nexus` at Prashant's go-ahead). It serves obliged entities (banks, payment and e-money institutions, credit institutions, fintechs, insurers), with priority Sweden → Finland, Denmark, Norway, Iceland → EU/EEA → global.

- **M1 (before the Verified CPO interview):** a working vertical slice: screen → explain → adjudicate → audit, plus authority-specific delisting, source outage handled as "incomplete", and Assist case summaries. It runs locally with one command and in CI.
- **M2+:** the production-readiness roadmap (§11), built phase by phase.

It must not copy proprietary software, data or UI, imply affiliation with Verified or any vendor, or claim certification or vendor equivalence.

### 1.3 Non-negotiable principles
1. Correctness, provenance, privacy, security, reproducibility, explainability and safe handling of uncertainty come before feature count.
2. Never label anyone a criminal, terrorist or sanctioned person because of a similar name, nationality, PEP status or an AI score.
3. Never return a false clearance. An error, an outage or stale data means *incomplete*, never *clear*.
4. Keep five things apart: **retrieval → identity adjudication → legal applicability → risk assessment → customer decision.**
5. Synthetic data by default. No real customer data, identifiers, documents or investigation records in public AI tools or repos.
6. Never fabricate sources, provider APIs, endpoints, tests, results, deployments or customers.

### 1.4 Stop-gates (ask Prashant first)
Paid services, real personal data, public deployment, secrets or API keys, live connections to providers or registries, sending anything on his behalf, renaming or deleting repos, and anything with material legal risk. For everything else, pick a justified default, record it in an ADR and continue.

### 1.5 Working method
- Start each session by reading `PROJECT_STATE.md`, `AGENTS.md`, the latest ADRs and `git log`. The repository is the source of truth.
- Maintain `AGENTS.md`, `PROJECT_STATE.md`, `CHANGELOG.md`, `docs/decisions/` (ADRs) and `docs/evidence/` (actual command output) so any AI or human can resume without guessing.
- Build a working vertical slice before widening. A plan is never reported as built. Mocked features are labelled MOCK in the code, the UI and the docs.
- If an environment can't be reached, write the files and commands and mark them **UNEXECUTED**.

---

## 2. Product: problem, scope line, KPIs

### 2.1 Problem statement (evidence-based)
- FI Supervision 30 (published 9 Dec 2024): FI tested the sanctions screening of 19 banks, and no bank's system found every listed name in the test. Effectiveness tended to rise with bank size, and transaction screening tended to outperform customer screening. <https://www.fi.se/en/published/reports/supervision-reports/2024/fi-supervision-30-the-banks-can-strengthen-their-sanction-screening/>
- EBA/GL/2024/14 and /15 on restrictive-measures policies, procedures and controls apply from 30 Dec 2025.
- The UK Sanctions List became the only UK designations list on 28 Jan 2026 (the OFSI Consolidated List is closed), a live example of why source adapters and list-change handling matter.
- The pain on both sides: missed true hits (regulatory risk) and floods of false alerts (cost, onboarding delay). The product must measurably reduce analyst workload **without** lowering detection.

### 2.2 Scope line
**M1 slice (build now):** sanctions and PEP name screening of persons and organisations; explainable candidates; identity evidence kept separate from name similarity; the nine result states (§7.4); per-authority designations with lifecycle and delisting; dataset snapshots with freshness, where an outage or stale data gives SCREENING_INCOMPLETE; tenant-scoped API with API keys; review queue with four-eyes, reasons and an expiring, evidence-bound false-positive suppression; hash-chained audit; Assist case summary; sv/en analyst UI; gold-set evaluation with a held-out split; demo script.

**M2:** Postgres with row-level security and migrations, OIDC, ongoing monitoring subscriptions and webhooks, one real official list adapter (UN or EU, after checking terms), HMAC blind-index identifier verification (personnummer, organisationsnummer, LEI), bitemporal "as known at" replay.

**M3:** KYB/UBO graph and ownership screening, PEP/RCA roles, adverse-media evidence model, transaction-monitoring simulator with a versioned rule DSL and backtesting, payment screening, goAML draft export (demo-marked).

**Later, each with a written trigger:** real commercial connectors, OpenSearch, Kafka, graph database, crypto/CPF modules, on-prem packaging.

### 2.3 KPIs (computed by code, never typed in by hand)
1. Recall on true matches in the held-out gold set (target: no regression from the last release).
2. False alerts per 100 screenings in the held-out set.
3. Share of alerts closed with a cited reason (target 100%).
4. List-change-to-rescreen latency in the simulator.
5. Assist grounding rate: share of summary sentences that cite an evidence ID that exists (target 100%; otherwise Assist abstains).

### 2.4 Product artefacts (short and sharp)
PRD (≤ 4 pages), personas (MLRO, analyst, investigator, ops manager, integration engineer, auditor, privacy officer, admin), jobs-to-be-done, three journeys (onboarding screen, list change, outage), user stories with acceptance criteria, risk register, roadmap with prioritisation rationale, business model and pricing hypotheses (labelled hypotheses), build-vs-buy, and "why a bank would integrate this".

### 2.5 Market and competitor research
Benchmark Pliance/Verified, Trapets, LSEG World-Check, Dow Jones, LexisNexis (Firco, Bridger, WorldCompliance), NICE Actimize, Nasdaq Verafin, SAS, ComplyAdvantage, Fenergo, Perfios/Karza, Unit21, Flagright, Sardine, Alloy, ComplyCube and OpenSanctions/yente. Date every claim and link the source. Keep vendor claims, regulator findings and independent evidence separate. Mark unknown prices and contracts as unknown. Do not rank vendors without comparable evidence.

---

## 3. Regulation and data governance
Build a **traceability register** (CSV under `docs/compliance/`): requirement → control → code path → test ID → evidence file. It is never a blanket compliance claim. Check consolidated law and effective dates at the time of use.

The register covers GDPR Arts 5, 6, 9, 10, 12–22, 25, 28, 30, 32–35, 44–49 and 87; the Swedish AML Act 2017:630 (esp. ch. 5); the Swedish Data Protection Act 2018:218 ch. 3 (personnummer); FFFS 2017:11 as amended; EBA/GL/2024/14 and /15 (apply from 30 Dec 2025); AMLR 2024/1624 (generally applies from 10 Jul 2027; retention and automated-decision provisions); AMLD 2024/1640; AMLA 2024/1620; DORA 2022/2554; Regulation 2023/1113; applicable sanctions regulations; FATF; Wolfsberg. eIDAS, NIS2 and the AI Act only after a scope assessment. For Finland 444/2017, Denmark, Norway 2018 and Iceland 140/2018, check current law and EEA incorporation. Label each entry as binding law, supervisory guideline, industry practice or design choice.

Policy records carry: jurisdiction, obliged-entity type, activity, authority, citation, URL, effective from/to, review status, version, control, owner, test ID. Never apply every sanctions regime to everyone. Ownership/control, geographic and sectoral rules are separate modules.

Privacy: controller and processor roles per purpose and dataset; lawful basis; minimisation; Art 9/10 safeguards; DPA, ROPA, DPIA and TIA before any live data. No cross-tenant pooling of case data (also consider Swedish AML Act ch. 5 limits on combining suspicion registers). Data-subject requests are routed to authorised staff and respect tipping-off and secrecy rules. Hosting in Sweden/EEA is a design preference, not a claimed legal mandate. Retention by dataset, purpose and trigger, with scoped legal holds, deletion propagated to indexes, caches and exports, and evidence of deletion. No permanent blacklist.

---

## 4. Architecture and engineering standards
- **Shape:** modular monolith plus one worker. Boring and auditable beats clever.
- **Stack (decided for M1, see the ADRs):** Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2 + Alembic, SQLite for local/CI and PostgreSQL 16 via Docker Compose (RLS in M2), server-rendered UI (Jinja2 + HTMX, no build step) with React only if the UI outgrows it, pytest, Playwright for the e2e demo path, ruff. Matching stays standard-library plus the existing engine; RapidFuzz only if benchmarks justify it.
- **Repo layout:** `apps/api`, `apps/web` (templates/static), `packages/{domain,matching,sources,policy,cases,assist,audit}`, `workers/`, `migrations/`, `fixtures/synthetic/`, `tests/{unit,integration,acceptance,validation,e2e}`, `docs/`, `scripts/`, `.github/workflows/`. Each folder has a README of one paragraph.
- **Engineering rules:** typed schemas, UTC timestamps, ISO 3166 / ISO 4217 codes, API versioning (`/v1`), idempotency keys, correlation IDs, a pinned lock file, `.env.example`, a Makefile (`make dev`, `make test`, `make demo`, `make eval`), one-command start.
- **Security:** tenant scope enforced in every query (tested), API keys hashed at rest, RBAC (analyst, reviewer, MLRO, auditor, admin), maker-checker, no PII in URLs, logs, metrics or traces (tested), safe CSV/XML parsing (defusedxml, size limits), prompt-injection defence in Assist, dependency scanning and SBOM in CI. Threat model in STRIDE form.
- **Resilience (documented now, exercised later):** SLOs, RTO/RPO, backup/restore drill, incident runbook, vendor exit/data portability, DORA Art. 30 contract-evidence checklist.

---

## 5. Sources and provider hub
A provider interface with: capabilities, auth, rate limit, fetch snapshot/delta, screen, verify, health, freshness, provenance, licence tags, export/delete. **Mock adapters** for commercial services, clearly labelled. Real public adapters only after checking the official endpoint and reuse terms: EU financial sanctions file, UN Security Council consolidated list, OFAC Sanctions List Service, UK Sanctions List (the OFSI list closed on 28 Jan 2026). OpenSanctions only under its licence terms.

Ingestion: staging → schema check → safe parse → checksum → normalise (preserving the raw record) → diff against the last snapshot → **anomaly guard** (an unexpected drop of more than X% quarantines the snapshot instead of delisting) → atomic publish → rescreen the affected customers. Last-known-good is used only inside the freshness policy. Outside it, results are DATA_STALE or SCREENING_INCOMPLETE. Absence from a feed is never a delisting.

---

## 6. Data model and temporal lifecycle
Entities: Person, Organisation, Vessel; Name/Alias (original script kept); Identifier; Address; Relationship; Source; SourceRecord; DatasetSnapshot; Designation (per authority and programme); DesignationVersion; PEPRole; MediaEvidence; Customer; ScreeningRequest; Candidate; EvidenceFeature; ScreeningResult; Alert; Case; Decision; Suppression; PolicyVersion; AuditEvent; RetentionPolicy.

Rules: assertions stay separate from resolved identity; contradictions and their origin are kept; precision is tracked (year vs full date). Merges are reversible. Status is kept **per authority and programme**, never as one `is_sanctioned` flag. Designation states: ACTIVE, AMENDED, SUSPENDED, DELISTED, CORRECTED, UNKNOWN. Valid time and system time are both recorded (bitemporal) so "what applied on date D" and "what we knew at decision time T" can both be replayed. A verified delisting closes only that authority's designation, rescreens, invalidates the related suppressions, opens review tasks and never releases funds or closes cases automatically.

---

## 7. Identity search and resolution: correctness first

### 7.1 Separate capabilities, separate permissions
Screen a customer; search permitted reference intelligence; verify an identifier (authorised workflows only); look up a case. No people-finder, no reverse lookup, no population search, no scraping.

### 7.2 Pipeline
1. Validate the request and the policy.
2. Normalise: keep the raw spelling (restricted); derive Unicode NFKC, casefolded and locale-aware variants. Nordic letters (å ä ö æ ø), Icelandic patronymics, Finnish compounds, hyphenated and multiple surnames, and Arabic/Cyrillic/Greek/Persian/Indic/CJK scripts each get tests. Meaningful distinctions are never stripped from the stored original.
3. Retrieve candidates broadly: exact, token/order, n-gram, Damerau-Levenshtein, Jaro-Winkler, phonetic and transliteration channels. Recall@K is measured separately from final ranking, and candidates are never truncated silently.
4. Evaluate the evidence: name similarity, then corroboration and contradiction per attribute (DOB precision, nationality, identifiers by issuer/type/date, address). **Missing is unknown, not a disagreement.**
5. Classify and route.

### 7.3 Scores kept apart
Name similarity, identity-evidence score, source quality, completeness, designation applicability and customer risk are separate fields. A 100% string match is not 100% identity. A fuzzy score is not a probability unless calibrated. No name-only automatic confirmation or rejection.

### 7.4 Result states (three separate axes in the schema)
- **Job health:** COMPLETE / SOURCE_UNAVAILABLE / DATA_STALE / SCREENING_INCOMPLETE.
- **Candidate state:** POTENTIAL_MATCH / INSUFFICIENT_INFORMATION / STRONG_MATCH_PENDING_REVIEW.
- **Decision (human):** CONFIRMED_MATCH / FALSE_POSITIVE.

`NO_MATCH_FOUND` only when the job is COMPLETE across the required scope.

### 7.5 Identifiers
Stored encrypted. Exact lookup through a tenant-separated keyed HMAC blind index with key rotation. Display masked. Field permissions, rate limits and audit apply. Checksum validity proves format, not ownership. Identifiers are never fuzzy-matched. Country packs (Sweden first: personnummer, samordningsnummer, organisationsnummer; then NO, FI, DK, IS, IN, UK, LEI, passport) cover format and checksum only until an authorised integration exists. No invented eID/BankID integrations, and no credentials stored.

### 7.6 Suppression
A false-positive suppression is scoped (customer × designation × policy), bound to the evidence it was based on, expires, and is invalidated when either side changes. A name is never whitelisted.

---

## 8. Modules beyond the slice

### 8.1 KYC/KYB/UBO (M3)
CDD/EDD onboarding and periodic review; registry verification (mock first); ownership/control graph with dated, uncertain percentages; ownership-based restrictions as their own policy module.

### 8.2 PEP and adverse media (M3)
PEP/RCA roles with country, dates and source. Former-PEP handling follows current law, not "high risk forever". PEP status is not criminality. Adverse media keeps citation, date, language, event type, allegation vs conviction vs acquittal/correction, reliability and reviewer status. No unauthorised scraping and no full-article storage.

### 8.3 Monitoring and payments (M3)
Ongoing rescreening (scheduled and event-driven); payment screening (payer, payee, intermediaries, jurisdictions); a transaction-monitoring simulator with event time, dedupe, FX provenance, late events, baselines and a versioned rule DSL with approval, shadow mode, backtest and replay. Thresholds are labelled illustrative, never presented as regulator standards. Anomalies are indicators, not proof.

### 8.4 Assist: AI case copilot (M1, small; grows later)
- **Does:** drafts a case summary and a suggested next step from the case's own evidence records. Every sentence cites evidence IDs. Explains contradictions. Drafts the reviewer's reason text for a human to edit.
- **Never:** decides, clears, confirms, files a SAR, invents evidence, or reads untrusted text as instructions (input is delimited and treated as data).
- **Abstains** when the evidence is insufficient or conflicting, and says so.
- **Runs offline by default** with a deterministic template engine, so tests and the demo need no API key. An optional LLM back end (behind a gate, key from env) must pass the same grounding eval: no uncited sentence, no unknown evidence ID, abstention on the planted-conflict cases, resistance to injected instructions.
- Logged: model or engine version, prompt hash, evidence IDs used, the reviewer's edits.
- AI Act / GDPR applicability assessment recorded as an ADR.

---

## 9. Analyst experience, APIs, reporting
- **UI (sv/en, WCAG 2.1 AA, keyboard-first):** dashboard; single and batch screening; candidate comparison showing matching, contradicting and unknown fields side by side; source freshness and coverage; designation timeline per authority; review queue; case timeline with Assist panel; audit explorer; integration health; tenant settings. Uncertainty is explicit and identifiers are masked. Roles: investigator, reviewer, MLRO, auditor, admin.
- **Cases:** assignment, SLA, evidence, reason codes, escalation, maker-checker, reopen, historical reconstruction. SAR content is restricted from customer-facing roles (tipping-off). goAML export (Finanspolisen) is draft-only and marked DEMO; no live submission.
- **API (OpenAPI, examples, sandbox):** `POST /v1/screenings`, `GET /v1/screenings/{id}`, candidates, adjudication, batch jobs, customers, monitoring subscriptions, cases, list versions and snapshots, provider health, policy versions, webhooks (signed, retried, replay-protected); later transactions and payment screenings. Scoped API keys, idempotency keys, correlation IDs, pagination, clear errors, no sensitive values in URLs.

---

## 10. Validation and release gates
- **Gold sets:** fictional identities with explicit labels, covering same-name non-matches, misspellings, multilingual/script variants, aliases, common names, changed passports, contradicting DOBs, related companies, delistings, corrections, source failures, tenant isolation and expired retention. **Split by identity into dev and frozen held-out sets before any tuning**; the held-out file carries a checksum asserted in CI.
- **Metrics:** recall@K, precision and recall, FP/FN rates, PR curve, abstention/coverage, slices by script and name frequency, confusion matrix, n, and Wilson 95% intervals. List-change latency. Assist grounding rate. Threshold selection is documented. Never claim 100% from a demo fixture.
- **Performance goals** are labelled assumptions until load-tested (p95 latency, throughput, queue lag).
- **Mandatory acceptance tests (each is a named test):** identical name with nothing else → unresolved, not confirmed; typo → correct candidate retrieved; same name plus verified contradicting identity → not confirmed; verified multi-field agreement → STRONG_MATCH_PENDING_REVIEW; NO_MATCH_FOUND only when the job is complete; provider outage or stale feed → incomplete, never clear; failed or truncated download → no mass delisting (quarantined); verified delisting changes only that authority/programme and opens review; other authorities' active designations stay visible; historical replay uses the original policy and source versions; no cross-tenant access through API, search, jobs or cache; restricted identifiers absent from logs; expired data removed per policy; a reviewer cannot approve their own case under dual control; a duplicate transaction creates no duplicate alert; Assist cannot invent evidence or approve/reject; the synthetic SAR export is marked DEMO.
- **Production requires** legal and privacy sign-off, data licences, independent validation, a penetration test, a recovery exercise, customer acceptance and contracts. The prototype is never described as certified or production-ready.

---

## 11. Phases, time boxes and definition of done

| Phase | Time box | Done when |
|---|---|---|
| **0: foundations** | ½ day | Master prompt v2, AGENTS/PROJECT_STATE/CHANGELOG, ADRs 0001–0005, source register (dated), traceability CSV seeded, PRD skeleton |
| **1: M1 slice** | ~3 days, **before the CPO interview** | §2.2 M1 scope runs with `make dev`; acceptance tests for the slice pass in CI; held-out eval reported; Assist grounding eval passes; demo script rehearsed; screenshots in README |
| **2: hardening** | 1–2 weeks | Postgres + RLS with tenant-escape tests, OIDC, monitoring and webhooks, one official adapter (terms verified), blind-index identifiers, bitemporal replay |
| **3: breadth** | 2–4 weeks | KYB/UBO, PEP/RCA, adverse-media evidence, TM simulator + rule DSL, payment screening, goAML draft |
| **4: production readiness** | ongoing | Real connectors under licence, load tests, resilience drills, procurement pack, independent review |

At the end of every session: tests run, actual output saved under `docs/evidence/`, `PROJECT_STATE.md` updated (done / in progress / next / blockers / numbers), CHANGELOG entry, commit pushed, CI green.

---

## 12. Documentation (plain English first)
Every technical document starts with a plain-English summary, why it matters and one worked example, then how it is built and tested, its limits and its sources. Acronyms are expanded on first use; there is also a glossary. Required for M1: README (5-minute quickstart and screenshots), glossary, PRD, ADRs, matching explainer (worked examples and pseudocode), evaluation report (actual numbers), API guide, threat model (short), demo script, interview Q&A. Others are stubs marked PLANNED until built. **Documentation is never proof of compliance.**

---

## 13. Demo and interview narrative

**Demo (10–15 min, all fictional):**
1. Two customers named *Samir Example*: one corroborated by DOB and nationality, one contradicted. Same name, different outcome, and why.
2. A misspelling still retrieved.
3. Analyst review with four-eyes, the Assist summary with citations, and the audit trail.
4. An EU delisting while the UN designation stays active.
5. A provider outage giving SCREENING_INCOMPLETE, never "clear".
6. A list change triggering a rescreen.
7. Eval numbers, with their caveats.
8. What is not built yet.

**Narrative:** "An independent prototype I specified and directed, built with AI coding tools under my review, on synthetic data, inspired by public requirements. Not Verified's system and not production-ready. Here is what I decided, what I measured and what I'd do next at Verified." Prepare two-minute answers on trade-offs, build-vs-buy, pricing hypotheses, customer value, go-to-market, adoption metrics, how to cut manual work without lowering detection, AI governance, and "what did you build vs what did AI build?".

## 14. First response in a new session
(a) Read the state files and `git log`; (b) report the actual current state and test results; (c) restate the next phase's done-criteria; (d) do the work; (e) report actual outcomes, blockers and the next step. Keep `PROJECT_STATE.md` current.
