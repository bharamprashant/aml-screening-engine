# Security

AML Nexus is a prototype. Please do not put real personal data into any hosted instance.

**Reporting:** open a private advisory under Security → Report a vulnerability on GitHub. Do not open a public issue for security problems.

**Built-in controls:** hashed API keys with roles; tenant scope on every query (cross-tenant access returns 404); identifiers stored only as a keyed hash (key from a server secret) plus a masked form; hardened XML parsing with size caps; security headers (CSP, frame denial, no-sniff, HSTS on HTTPS); per-key rate limiting; request size cap; hash-chained audit log; no personal data in URLs or logs (tested).

**Automated checks:** CI tests (including acceptance tests for tenant isolation and log hygiene), `pip-audit` on pinned dependencies, CodeQL, Dependabot, GitHub secret scanning.

**Not yet:** OIDC/SSO, database row-level security, key rotation tooling, audit-head anchoring, penetration test. See `docs/DEPLOYMENT.md`.
