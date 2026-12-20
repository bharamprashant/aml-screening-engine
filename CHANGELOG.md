# Changelog

## 0.9.2 (20 Dec 2026)
- New public pages: `/changes` (hours since the last successful check per list, recent daily checks with added/changed/delisted counts, read from the system audit trail) and `/evidence` (the committed eval table with its caveat). Neither shows customer data; both 404 unless public mode is on.
- Fix: `eval/RESULTS.md` and the README were stale. Current figures on the 90 labelled queries: lender-standard 100% recall, 4 false alerts (11%), precision 93%; wallet-lowvalue 100% recall. Regenerated and corrected.
- Fix (untested against the real EU server): the EU download failed on 17-19 Dec with "HTTP 307 ... infinite loop", so the EU list is stale. Downloads now keep cookies for the one request, which resolves a cookie-gated redirect loop. Tested against a local server that behaves that way; needs one real `lists-update` run to confirm.
- Finding: after the cookie fix the EU site returns a web page, not the file. The EU file is meant for registered users with a personal token; the shared public token is probably blocked. The EU address now reads `NEXUS_EU_FSF_TOKEN` (optional repository secret) and falls back to the old token. Needs a free FSF account and a decision by the owner.
- Open question: OFAC reports about 2,200 "changed" entries on each daily check, far more than OFAC publishes. Cause not yet found.
- Not built: UK sanctions list (the official host is not reachable from the build workspace, so an adapter could not be tested against the real file).

## 0.9.1 (19 Dec 2026)
- Assist page and `GET /v1/assist/report` now also show draft-reason use (decisions submitted with the draft's placeholder still in) and MCP tool-call counts, errors and median/95th-percentile latency read from the audit log. `/mcp` is described in the API docs.
- Live check as a user found three wrong policy Q&A answers (audit chain, source down, strong-match approval). Added `docs/POLICY_FAQ.md` (answers written from the code), put it in the knowledge base and the image, and added 7 eval questions (25 answerable: top-1 22, top-3 25; 8/8 out-of-scope refused).
- Policy Q&A now ranks only passages that cover enough of the question, so a near tie no longer causes a refusal.
- Monitor page: the operating-point table now says what its threshold and "real cases caught" mean.

## 0.9.0
- New: **MCP** (Model Context Protocol). Seven read-only tools (screen a name without storing it, list cases, read a case and its evidence, verify the audit chain, ask the policy notes, run the bounded investigator). Local stdio server on the official SDK (`python -m nexus.mcp_server`) and an online endpoint `POST /mcp` (stateless JSON-RPC, hand-written because the SDK costs about 50 MB of memory on the 512 MB host). Online it serves only the public playground tenant (auditor role) unless a key is sent; Origin allow-list; 30 requests a minute; every call is written to the audit trail without the names typed in. There is no write tool. Tested with the official SDK client over HTTP and stdio.
- New: Assist engine slot. A selected engine's output must pass a structure check and a new content check (numbers, names and risk words must be in the cited evidence) or the template summary is shown with the reason; abstention stays in code. Attack test with a deliberately bad stand-in model: 12 of 12 attacks blocked, grounded control accepted (it found and fixed one real gap: a customer name containing "PEP" counted as evidence). Optional model engine (`nexus/assist_llm.py`) is wired and OFF; enabling needs a paid key and approval. Reports model id, prompt version, tokens, latency; call cap and cache.
- New: policy Q&A (`nexus/policy_qa.py`): retrieval over the governance notes, quoted passages with sources, refusal when nothing answers; `GET /v1/policy-qa`. Eval (author-written): 16/18 top-1, 18/18 top-3, 8/8 out-of-scope refused.
- New: bounded investigator agent (`nexus/agent.py`): three allow-listed read-only tools, step cap, full trace, proposal with decision always None.
- New: Assist governance page `/ui/assist` (model card, controls, attack results, reviewers' agreement with Assist's lean, policy Q&A) and `GET /v1/assist/report`.
- README brought up to date (non-Latin matching, Monitor and mock filing were listed as not built).

## 0.8.1
- real-lists CI: a source that is unreachable (maintenance page) is a warning, not a failure, and the other lists are still validated; the job fails only if a list cannot be validated for another reason or if no list could be reached. Stops red emails during an EU server outage.

## 0.8.0
- New: mock regulatory filing (simulation only). From a case with a confirmed or escalated candidate: draft a suspicious-activity report from the case record, edit it, run pre-submission checks (subject, identifier, listed entry, narrative length and placeholders, grounds, analyst review, destination), approve it with a second person (reviewer or MLRO, not the drafter), "submit" it (records a receipt labelled mock, sent=false, with a content hash), simulated status tracking, filing clock (internal target, default 3 days, NEXUS_FILING_DUE_DAYS), refile as continuing activity (new version pointing back), evidence pack per report and a period export. Pages /ui/reports and /ui/reports/{id}; API tag "3b. Mock filing (simulation)"; new table filing_reports; every step audited. Nothing is ever sent to an authority. Idea taken from a vendor's article on AML reporting software.

## 0.7.6
- Memory: building a list index is serialised (two requests no longer build the same 25,000-record index at once) and records are loaded as columns and parsed immediately, without ORM objects or raw copies. Fixes a second out-of-memory restart on the 512 MB instance after the 250-hour change.

## 0.7.5
- Temporary demo setting raised from 150 to 250 hours (NEXUS_PUBLIC_MAX_AGE_HOURS, default now 250) because the EU list server is still down. Restore with 48.

## 0.7.4
- Fix: the free Render instance ran out of memory (512 MB) once the EU list was accepted again, because the sandbox and the playground tenants each built their own index of the same ~25,000 real records. Each list is now indexed once and shared by every tenant (`_Composite` over per-list indexes). Results are unchanged (187 tests).

## 0.7.3
- Temporary demo setting: the public Try-it and playground accept list data up to 250 hours old (was 48) while the EU list server is down. Result detail still shows the real age. Restore with NEXUS_PUBLIC_MAX_AGE_HOURS=48.

## 0.7.2
- Fix: on 17 Dec the EU list address answered with a web page instead of the XML list, so `lists-update` and `real-lists` failed. Nothing was ingested and nobody was delisted (the XML parser refused it). `download` now retries 3 times, asks for XML, and raises `SourceUnavailable` with a plain message if it still gets a web page; `lists fetch` prints `SOURCE_UNAVAILABLE`, keeps the previous snapshot and exits 2. Two tests added.

## 0.7.1
- Fix: whole-book transaction-monitoring evaluation and bulk ingestion made one database query per customer or event, which timed out on the remote Neon database (fine locally). Rules, transactions and screening/Fraud Hunter context are now loaded once per request; ingestion checks duplicates and late events with two queries per batch. Behaviour and results are unchanged (19 monitor tests).

## 0.7.0 (12 Dec 2026): Nexus Monitor and batch screening
- Transaction monitoring (retrospective, never blocks or reports): idempotent ingestion with reconciliation, immutable revisions with corrections and reversals, late-event flag, typed properties, counterparty kept only as keyed hash + masked form; JSON rules (aggregate, rapid_in_out, dormant, profile_deviation) with 12 illustrative starter rules; scores and bands; NOT_EVALUATED is never a clearance; DRAFT -> SHADOW -> ACTIVE with four-eyes activation and rollback; backtest with operating-point table on a synthetic labelled book; runs stored and replayable; one case per customer with four-eyes closing; cited narrative (T1, T2...); screening and Fraud Hunter shown as separate context. Routes `/v1/tm/...`, public demo `/monitor` and `/v1/sandbox/monitor`.
- `POST /v1/screenings/batch` (up to 200, reconciliation that always balances, per-item idempotency); results carry engine and policy version.
- Docs: `docs/INTEGRATION_GUIDE.md`, `docs/research/transaction-monitoring-landscape.md` (about 33 platforms, two research sources).
- 35 new tests (184 pass, 1 skipped).

## 0.6.0 (6 Dec 2026)
- Fraud Hunter module (link analysis, velocity, shared markers with dispute/expiry, risk signals), demo page `/fraud-demo`, API routes, synthetic evaluation, 19 tests.
- EU high-risk third-country table (`nexus/reference.py`).
- Fix: naive/aware datetime comparison for markers on SQLite.
- Docs: FRAUD_HUNTER, SYSTEM_KNOWLEDGE_END_TO_END, Verified data sources, fraud bureau research.

## 0.5.0 (6 Dec 2026)
- Search: typo/phonetic/script/given-name tolerance, bounded candidates, 3 evaluation sets with CI gates, real-data damage test, function caching. See PROJECT_STATE.md for numbers.

## 0.4.1, 6 Dec 2026: live deployment
- Live at https://aml-nexus.onrender.com (Render free + Neon free).
- `postgres://` / `postgresql://` URLs accepted and TLS required for remote Postgres.
- List import batched (was one DB round trip per record; minutes against Neon).

## 0.4.0, 4 Dec 2026: public access
- Landing page; public "Try it" page and `POST /v1/sandbox/screenings` (no key, stores nothing, 10/min per client, identifiers refused).
- Public playground tenant with published analyst/reviewer/auditor keys, reset nightly (`python -m nexus playground-reset`, run by `lists-update`).
- Privacy page; docs/PUBLIC_USE.md.
- Synthetic demo lists renamed SYN-UN / SYN-EU so they can never shadow the real UN / EU lists.
- Start-up warm-up builds the search index before the first visitor.
- Demo-run fixes: delisting tasks only for confirmed matches, identity-based suppression fingerprint, confirmed matches link to their case, /docs CSP.

## 0.3.0, 4 Dec 2026: hosting readiness
- Incremental list storage: record versions stored once, unchanged downloads add no snapshot.
- Non-Latin names transliterated for matching (anyascii); found by the real-lists job (EU self-retrieval 72.5%).
- Security: identifier key from NEXUS_MASTER_KEY, no guessable keys when NEXUS_DEMO=0, security headers, rate limit, body cap, secure cookies, pip-audit, CodeQL, Dependabot, SECURITY.md.
- Free hosting: render.yaml (Render, Frankfurt), Neon Postgres (EU), daily `lists-update` job; docs/DEPLOYMENT.md.

## 0.2.0, 4 Dec 2026: AML Nexus M1 slice
- New `nexus/` system on top of the engine: per-authority designations, immutable snapshots with quarantine and named approval, source health (live vs snapshot, freshness, last-known-good), three result axes, evidence features, maker-checker cases, scoped expiring suppressions, list-change monitoring, replay, blind-indexed identifiers, hash-chained audit, Assist summaries.
- REST API (`/v1`, OpenAPI at `/docs`) and sv/en analyst UI; tenants, API keys, roles.
- Real official list adapters: UN, EU FSF, OFAC SDN; daily `real-lists` CI job validates them on the live files.
- PostgreSQL 16 via Docker Compose; CI runs the Postgres test as a service container.
- `docs/MASTER_PROMPT.md` v2, ADRs 0001–0006, licence, research and traceability registers, demo script.
- 36 new tests (35 run on SQLite, 1 on PostgreSQL).

## 0.1.0, 4 Dec 2026: engine
- Explainable name matching, per-client thresholds, four-eyes review, delta re-screening, hash-chained audit, eval, 59 tests.
