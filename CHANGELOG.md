# Changelog

## 0.2.0, 4 Dec 2026: AML Nexus M1 slice
- New `nexus/` system on top of the engine: per-authority designations, immutable snapshots with quarantine and named approval, source health (live vs snapshot, freshness, last-known-good), three result axes, evidence features, maker-checker cases, scoped expiring suppressions, list-change monitoring, replay, blind-indexed identifiers, hash-chained audit, Assist summaries.
- REST API (`/v1`, OpenAPI at `/docs`) and sv/en analyst UI; tenants, API keys, roles.
- Real official list adapters: UN, EU FSF, OFAC SDN; daily `real-lists` CI job validates them on the live files.
- PostgreSQL 16 via Docker Compose; CI runs the Postgres test as a service container.
- `docs/MASTER_PROMPT.md` v2, ADRs 0001–0006, licence, research and traceability registers, demo script.
- 36 new tests (35 run on SQLite, 1 on PostgreSQL).

## 0.1.0, 4 Dec 2026: engine
- Explainable name matching, per-client thresholds, four-eyes review, delta re-screening, hash-chained audit, eval, 59 tests.
