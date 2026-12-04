# Project state

**Updated:** 4 Dec 2026 · **Phase:** 1 (M1 slice), functionally complete; deployment pending Prashant's accounts.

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
