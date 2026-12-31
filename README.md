# AML Nexus

**Live demo: https://aml-nexus.onrender.com** (free tier; first load can take ~50 s)

[![CI](https://github.com/bharamprashant/aml-screening-engine/actions/workflows/ci.yml/badge.svg)](https://github.com/bharamprashant/aml-screening-engine/actions/workflows/ci.yml)
[![real-lists](https://github.com/bharamprashant/aml-screening-engine/actions/workflows/real-lists.yml/badge.svg)](https://github.com/bharamprashant/aml-screening-engine/actions/workflows/real-lists.yml)

AML Nexus screens customers against sanctions and PEP lists, explains every potential match, routes it to the right people for review, and keeps a tamper-evident record of what was known and decided. It runs on real official lists (UN, EU, OFAC) or on synthetic data, through a REST API or an analyst UI in English and Swedish.

It is an independent prototype by a product manager who has built and bought AML screening in regulated fintech. It is not affiliated with any vendor, not certified, and not production-ready (see [What is not built](#what-is-not-built)). I set the requirements and made the product decisions; most of the code was written by AI coding tools under my direction and review, and every behaviour below is covered by tests that run in CI.

## Why it exists

Finansinspektionen tested the sanctions screening of 19 banks in 2024, and no bank's system found every listed name in the test ([FI Supervision 30](https://www.fi.se/en/published/reports/supervision-reports/2024/fi-supervision-30-the-banks-can-strengthen-their-sanction-screening/)). The usual fix, looser matching, floods analysts with false alerts. AML Nexus is built around four rules that address both sides:

1. **Similarity is not identity.** The name score is one piece of evidence. Date of birth, nationality and identifiers are compared one by one, and each is shown as agree, contradict or unknown.
2. **Never a false "clear".** If a required list is down or stale, the answer is `SCREENING_INCOMPLETE`, never `NO_MATCH_FOUND`.
3. **Lists change, per authority.** An EU delisting does not hide a UN designation. A person vanishing from a download is not a delisting.
4. **People decide; the AI drafts.** Strong matches need two different reviewers. The Assist summary cites its evidence and never decides.

## 5-minute quickstart

```bash
git clone https://github.com/bharamprashant/aml-screening-engine && cd aml-screening-engine
make install          # Python 3.10+; creates .venv with pinned dependencies
make dev              # fresh database with fictional demo tenants, then http://127.0.0.1:8000
```
Sign in with `demo-nordbank-anna` (analyst). The other demo keys are listed on the login page. API docs are at `/docs`.

Load the **real** official lists (needs internet; files are downloaded, never committed):
```bash
make lists            # UN, EU FSF, OFAC SDN → parsed, versioned, published or quarantined
```

With PostgreSQL in Docker instead of SQLite: `make up`. Hosting on free services (Neon + Render + GitHub Actions): [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md). Public "Try it" page and playground: [docs/PUBLIC_USE.md](docs/PUBLIC_USE.md). Security: [SECURITY.md](SECURITY.md).

### One API call
```bash
curl -s -X POST localhost:8000/v1/screenings -H 'X-API-Key: demo-nordbank-anna' -H 'content-type: application/json' -d '{
  "customer_ref": "C2", "name": "Samir Example", "dob": "1994-02-03", "dob_verified": true, "nationality": "SE"}'
```
The result has the same name similarity (100) as the listed Samir Example, but the state is `LIKELY_DIFFERENT_PERSON` because the verified date of birth clearly differs. Each source shows its status, and every candidate lists its evidence (E1…) and designations per authority (D1…).

## What it does

| Area | What is built | Where |
|---|---|---|
| Lists | Adapters for the UN, EU FSF and OFAC SDN official XML files (hardened parser, size cap). Immutable snapshots per authority. A record that disappears without a removal notice quarantines the snapshot until a named person approves it. Daily CI job validates the adapters on the live files | `nexus/adapters/`, `nexus/sources.py`, `.github/workflows/real-lists.yml` |
| Source health | Live providers vs local snapshots, a freshness policy per tenant, last-known-good only inside that policy | `nexus/sources.py` |
| Matching | Transliteration-aware name matching with match codes (from the engine), then evidence per attribute, kept separate from the name score | `amlscreen/`, `nexus/evidence.py` |
| Result | Three axes: job health, candidate state (`STRONG_MATCH_PENDING_REVIEW`, `POTENTIAL_MATCH`, `INSUFFICIENT_INFORMATION`, `LIKELY_DIFFERENT_PERSON`) and human decision | `nexus/domain.py` |
| Review | Cases with named reviewers, written reasons, maker-checker on strong matches, escalation, dedupe | `nexus/cases.py` |
| False positives | Suppression tied to the customer, the listing and the policy; expires; lapses on any change. Never a name whitelist | `nexus/screening.py` |
| Monitoring | List additions trigger re-screening of monitored customers against the changed entries; delistings open review tasks and never close anything automatically | `nexus/monitoring.py` |
| Replay | Re-run any past screening with its original snapshots and policy | `POST /v1/screenings/{id}/replay` |
| Identifiers | Stored only as a per-tenant keyed hash plus a masked form; personnummer/samordningsnummer and LEI checksum checks; never fuzzy-matched | `nexus/identifiers.py` |
| Assist | Evidence-cited case summary, abstains when evidence is thin or conflicting, validator rejects uncited or verdict sentences, injected text is quoted as data. A model engine can plug in behind a structure check, a content check and a template fallback; it is wired but **off**. Attack test: a deliberately bad model, 12 of 12 attacks blocked (own tests) | `nexus/assist.py`, `nexus/assist_llm.py`, `nexus/assist_attack.py`, `/ui/assist`, [docs/MODEL_CARD_ASSIST.md](docs/MODEL_CARD_ASSIST.md) |
| Agreement and use | How often reviewers' final decisions matched Assist's lean (with the disagreements to look at first), how often the draft reason was submitted with its placeholder still in, and MCP tool-call counts and latency from the audit log | `nexus/assist_report.py`, `GET /v1/assist/report` |
| MCP | Read-only tools for AI assistants (screen a name without storing it, read cases and evidence, ask the policy notes, verify the audit chain, run the bounded investigator): local stdio server on the official SDK, and an online endpoint for the public playground. No write tools exist | `nexus/mcp_*.py`, [docs/MCP.md](docs/MCP.md) |
| Agent | A bounded, read-only investigator: allow-listed tools, step cap, full trace, a proposal and never a decision. Scripted planner today; a model can replace the planner behind the same limits | `nexus/agent.py` |
| Policy Q&A | Retrieval over Nexus's own governance notes (keyword ranking, quoted passages with sources, refuses when nothing answers). Design check: 18 of 18 answerable questions in the top 3, 8 of 8 out-of-scope refused (author-written questions) | `nexus/policy_qa.py`, `eval/policy_qa_eval.py` |
| Monitoring | Nexus Monitor: governed transaction-monitoring rules with backtest, shadow mode and replay, on synthetic data | `nexus/tm*.py`, `/monitor` |
| Mock filing | Draft a report from a case, checks, second-person approval, simulated submission with a mock receipt. Nothing is ever sent to an authority | `nexus/reports.py`, `/ui/reports` |
| Audit | Hash-chained audit per tenant; tampering detected | `nexus/audit.py`, `/ui/audit` |
| Tenancy | API keys per user (hashed), roles (analyst, reviewer, MLRO, auditor, admin), every query tenant-scoped, foreign objects return 404 | `nexus/api.py`, `nexus/db.py` |
| Fraud Hunter | Link analysis on blind-indexed identifiers, velocity, closed-group shared markers (dispute, expiry), risk signals; referral only. Synthetic evaluation, design check | `nexus/fraud*.py`, [docs/FRAUD_HUNTER.md](docs/FRAUD_HUNTER.md), `/fraud-demo` |

The original name-matching engine and its own CLI are documented in [docs/ENGINE_README.md](docs/ENGINE_README.md).

## Evidence

- **Tests:** 200+ tests (engine, system, fraud; including the mandatory acceptance tests in [`tests/nexus/test_acceptance.py`](tests/nexus/test_acceptance.py)). CI runs them on Python 3.10 and 3.12, plus the core flow on PostgreSQL 16.
- **Matching eval (synthetic, same author):** exact match 25% recall; whole-name fuzzy 96% recall with 24 false alerts; the engine 100% recall with 4 false alerts (11%) on the lender policy. Public view: /evidence. See [eval/RESULTS.md](eval/RESULTS.md) and its caveats.
- **Real lists (4 Dec 2026):** UN 1,008, EU 6,303 and OFAC 17,718 records parsed; screening 200 sampled listed persons by name found the right record 200/200 on each list (median 88–255 ms). This checks parsing and retrieval on real data, not accuracy on misspelled names or false-positive rates ([details](docs/evidence/real-lists-2026-12-04.md)). See the latest [real-lists run](https://github.com/bharamprashant/aml-screening-engine/actions/workflows/real-lists.yml) for parse counts, self-retrieval and latency on the live UN, EU and OFAC files, and [docs/evidence/](docs/evidence/).
- **Traceability:** requirement → control → code → test in [docs/compliance/traceability.csv](docs/compliance/traceability.csv). This is a register, not a compliance claim.

## What is not built

PostgreSQL row-level security and migrations, OIDC/SSO, retention and deletion jobs, KYB/UBO ownership graph, adverse media, payment screening, any real connection to an authority (filing is a simulation), the UK Sanctions List adapter, a language-model engine switched on for Assist (the wiring exists and is off), embeddings-based retrieval, OAuth for the online MCP endpoint, drift monitoring, and an independently written evaluation set. The roadmap is in [docs/MASTER_PROMPT.md](docs/MASTER_PROMPT.md) §2.2 and §11.

## Documents
[System knowledge, end to end](docs/SYSTEM_KNOWLEDGE_END_TO_END.md) · [Fraud Hunter](docs/FRAUD_HUNTER.md) · [Master prompt v2](docs/MASTER_PROMPT.md) · [Decisions](docs/decisions/) · [Demo script](docs/DEMO_SCRIPT.md) · [Licence register](docs/sources/LICENCE_REGISTER.md) · [Research sources](docs/research/SOURCE_REGISTER.md) · [Engine design](docs/DESIGN.md) · [Match codes](docs/MATCH_CODES.md) · [Engine governance](docs/GOVERNANCE.md) · [Project state](PROJECT_STATE.md)

## Data and use
Customers and demo lists are fictional. Official lists belong to their authorities, are downloaded at run time and are not redistributed here. Do not use this for real compliance decisions or with real customer data without legal, privacy and security review.

## Licence
MIT (code only).

## Author

Built by Prashant Bharam, product and program manager in regulated fintech. Portfolio, case studies and writing: [prashantbharam.com](https://prashantbharam.com) · [LinkedIn](https://www.linkedin.com/in/prashant-bharam)
