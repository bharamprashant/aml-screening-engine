# ADR 0002: Stack for M1

**Status:** accepted, 4 Dec 2026

**Plain English:** boring, well-known tools that run on a laptop with one command and in CI in seconds.

| Choice | Why | Revisit when |
|---|---|---|
| Python, FastAPI, Pydantic v2 | Typed request/response models, OpenAPI for free, same language as the engine | never for M1 |
| SQLAlchemy 2; SQLite locally/CI, PostgreSQL 16 via Docker | One code path for both; Postgres tested in CI as a service container | M2: Alembic migrations + row-level security |
| Server-rendered UI (Jinja2), no JS build | Fast to build, accessible by default, nothing to compile | the UI needs rich interaction (UBO graph, rule simulator) |
| API keys hashed at rest, roles on the key | Simple, testable tenant isolation now | M2: OIDC (Keycloak locally, enterprise SSO adapters) |
| defusedxml + size cap for list parsing | Untrusted XML from the internet | never |
| No Redis/Kafka/OpenSearch/graph DB | Not justified by any measurement yet | measured latency or volume says so |

Rejected for M1: Next.js (build step, time), microservices (no scaling need), RapidFuzz (engine is already measured; add if benchmarks justify).
