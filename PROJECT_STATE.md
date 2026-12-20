# Project state

**Updated:** 12 Dec 2026 · **Phase:** 1 (M1 slice), functionally complete; deployment pending Prashant's accounts.

## Done (with evidence)
- Engine (`amlscreen/`): 59 tests; synthetic eval: exact 25% recall / whole-name fuzzy 96% with 24 false alerts / engine 100% with 3 false alerts (lender policy). Same author: design check, not a benchmark.
- System (`nexus/`): API + sv/en UI, tenants/roles, three result axes, evidence features, maker-checker, scoped suppressions, list-change monitoring, replay, blind-indexed identifiers (key from server secret), hash-chained audit, Assist, incremental record-version storage, security headers + rate limit. 49 system tests incl. mandatory acceptance tests; Postgres test passes on PG16 (local and CI).
- Real lists: UN, EU FSF, OFAC SDN adapters. `real-lists` CI run on 4 Dec 2026 (commit 027875f): UN 1,008 records, self-retrieval 200/200, median/p95 111/504 ms; EU 6,303, 145/200 (72.5%); OFAC 17,718, 200/200, 341/1,039 ms. EU gap traced to non-Latin names; fixed with anyascii transliteration. Latest run (6b7e813): UN/EU/OFAC all 200/200; median/p95 88/425, 255/768, 138/631 ms. A caching regression (EU/OFAC 0/200 at 51a02e1) was caught by this job and fixed with a regression test. Details: docs/evidence/real-lists-2026-12-04.md.
- Free hosting plan: Neon (DB) + Render (app) + GitHub Actions (daily list updates), `render.yaml`, `lists-update.yml`, `docs/DEPLOYMENT.md`.

## In progress / next
1. Prashant: create Neon + Render accounts, set the two secrets (docs/DEPLOYMENT.md steps 1–6). Public mode (Try it + playground) is on in render.yaml.
2. Report self-retrieval split by script (Latin vs non-Latin) so the Arabic gap is visible.
3. M2: Alembic migrations, Postgres RLS + tenant-escape tests, OIDC, retention jobs, key revocation CLI, UK Sanctions List adapter, Arabic transliteration, independent eval set, LLM Assist behind the validator.

## Blockers / gates
- Accounts and secrets: only Prashant can create them.
- Real customer data: not allowed until legal/privacy review.
- EU FSF reuse terms and download token: confirm on the primary page.

## Numbers to quote (with caveats)
See README "Evidence". Never quote 100% without "synthetic, same author".

## Search upgrade (6 Dec 2026, commits 4a4b766 + speed fix)
- Typo, sound-alike, script and given-name tolerant search; bounded candidate generation; docs/SEARCH_AND_EVALUATION.md and docs/INTERVIEW_GUIDE.md.
- Local: 131 tests pass. Name sets: dev 1484/1484 (tuned), hold-out1 134/134 (tuned), hold-out2 97/100 fresh; false alerts 1/95, 1/83, 0/70. Same author, design check.
- Real lists (real-lists run, 6 Dec): self-retrieval 200/200 on UN/EU/OFAC; median/p95 ms UN 73/245, EU 145/368, OFAC 119/476. Damage recall (100 each): typos, transposition, reversed 100%; drop-middle 97-99%; native script 100% (UN, EU).
- Peak process memory in the validator (all lists in one process, includes parsing): 601 MB; app-only steady state under 363 MB on a synthetic 25k list. Verify on Render after deploy.
- Regression found and fixed: first version was 2-3x slower on real lists; caching of pure functions fixed it.

## Fraud Hunter + knowledge docs (6 Dec 2026)
- New module `nexus/fraud*.py`: blind-indexed link analysis, velocity, closed-group markers (dispute/expiry), risk signals, referral only. 150 tests pass. Synthetic eval: later ring members 85-88%, benign false alerts 0-0.9%, first member 0%. Same author: design check.
- Docs: `docs/FRAUD_HUNTER.md`, `docs/SYSTEM_KNOWLEDGE_END_TO_END.md` (interview master), `docs/sources/verified-data-sources.md`, `docs/research/fraud-bureaus-and-public-data.md`.
- Gates: fraud sharing needs lawful basis + DPIA; EU high-risk list to re-check on EUR-Lex.

## Public list pages and eval fix (20 Dec 2026)
- `/changes` (list freshness and recent daily checks from the system audit trail) and `/evidence` (committed eval table with caveat) added; Dockerfile copies `eval/RESULTS.md`.
- `eval/RESULTS.md` and README were stale; corrected to lender-standard 4 false alerts (11%), precision 93%. 208 tests pass.
- OPEN: EU download fails with HTTP 307 loop since 17 Dec (cookie-jar fix pushed, unconfirmed). OFAC daily "changed" count (~2,200) unexplained.
- Not built: UK sanctions list (official host unreachable from the build workspace; needs a tested adapter and a memory check on the 512 MB host).

## AI controls and MCP (19 Dec 2026)
- MCP read-only tools (local stdio + online `/mcp` for the playground), Assist engine slot with attack test (12/12), model engine wired and OFF, policy Q&A (RAG, keyword ranking), bounded investigator agent, `/ui/assist` model card and agreement report. Docs: docs/MCP.md, docs/MODEL_CARD_ASSIST.md.
- Not built: model engine switched on (needs paid key + approval), embeddings retrieval, OAuth for MCP, drift monitoring, independent eval set, Assist edit-rate tracking (drafts are not stored).
- To deploy: Render Manual Deploy (adds /mcp, /ui/assist and docs files to the image). Online MCP is public once deployed (playground tenant only, read-only, 30 req/min).

## Mock filing (18 Dec 2026)
- Case -> draft suspicious-activity report -> checks -> second-person approval -> simulated submission with mock receipt -> status tracking, filing clock, refile, evidence pack/export. SIMULATION ONLY, nothing is sent anywhere; real filing needs the authority's onboarding and format. Code: nexus/reports.py, tests/nexus/test_reports.py. Not built: real FIU connections, cash-transaction batching, regulator-specific formats, filing from monitoring alerts.

## Nexus Monitor + batch screening (12 Dec 2026)
- New: `nexus/tm.py` (pure engine), `tm_store.py` (ingestion, rules, runs, cases), `tm_api.py` (routes), `tm_synth.py` (synthetic book + backtest), `/monitor` demo, `POST /v1/screenings/batch`, `docs/INTEGRATION_GUIDE.md`. 184 tests pass, 1 skipped (Postgres, needs a URL).
- Synthetic book (seed 7, 300 customers, 30 with injected patterns, 15 innocent look-alikes): at the review band 27 of 30 caught, 19 innocent alerted (all 15 look-alikes alerted: payroll company, landlord, house purchase), precision 0.59, recall 0.90. Same author, own labels: a design check, not a detection rate.
- Not built: segment baselines, rule-performance dashboard, ML anomaly layer, payment-blocking latency, Postgres run of the new tables (to run in CI), multi-currency conversion.
- Gates unchanged: real transaction data needs legal/privacy review; opening rule values are illustrative.
- To deploy: Render Manual Deploy (also brings earlier fixes 423d6c6, 2884f8e).
