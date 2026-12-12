# AML Nexus integration guide

For developers. Interactive reference: `/docs` on the running service. Everything here is a prototype on public lists and synthetic data; not certified, not production-ready.

## 1. Authentication and roles
Send `X-API-Key`. The key decides tenant, user and role (`analyst`, `reviewer`, `mlro`, `auditor`, `admin`). A client can never choose a tenant. Objects of other tenants return `404`, the same as a missing object. Keys are stored only as SHA-256 hashes.

## 2. Environments and versions
One API version (`/v1`). Every screening result carries `engine_version` and `policy_version`; every monitoring run stores the exact rule versions and transaction revisions it used. Changes that could alter a result are recorded in `CHANGELOG.md`. There is no SLA.

## 3. Errors and retries
| Code | Meaning | What to do |
|---|---|---|
| 401 | missing or unknown key | fix the key |
| 403 | your role may not do this | use another role |
| 404 | not found, or another tenant's object | do not retry |
| 409 | state conflict (already decided, same event id with different content, four-eyes) | read the message |
| 422 | invalid body | fix the field named in the message |
| 429 | rate limit (public routes 10 a minute, keyed 120 a minute) | back off and retry |
| 502 | an outside register is unavailable | retry later |

A failed required list check returns `SCREENING_INCOMPLETE`, never "no match". Treat it as "try again".

## 4. Idempotency
* `POST /v1/screenings`: send `Idempotency-Key`; a retry returns the same screening.
* `POST /v1/screenings/batch`: each item is keyed `<Idempotency-Key>:<customer_ref>`; a resent batch returns `REPLAYED` items.
* `POST /v1/tm/transactions` and `/batch`: the `event_id` is the key. Same content again is `DUPLICATE`; different content is `CONFLICT`.

## 5. Batch and reconciliation
Both batch routes return a `reconciliation` block that always balances (received = every outcome counted). One bad item never stops the others. For transactions, `GET /v1/tm/ingestions` lists each ingestion and the current stock (events, revisions, corrected, reversed, late, customers) so an operator can compare it with the source ledger.

## 6. Transactions: corrections, reversals, late events
Events are immutable. `POST /v1/tm/transactions/{event_id}/corrections` and `/reversal` add a new revision; the original stays. Late events are accepted and flagged `late`. Rules use the latest non-reversed revision; a stored run can be replayed on the revisions it used.
Amounts are compared in EUR; other currencies are stored and reported as excluded (`completeness.excluded_other_currency`). Counterparty accounts are stored only as a tenant-keyed hash plus a masked form. Custom `properties[]` are typed (`Boolean`, `Number`, `String`, `Date`) and validated.

## 7. Rules, shadow mode and activation
Rules are JSON (types: `aggregate`, `rapid_in_out`, `dormant`, `profile_deviation`); unknown fields are rejected. A new version starts as `DRAFT`, then `SHADOW` (evaluated, never scored), then `ACTIVE` by a different person with reviewer, MLRO or admin role and a written reason. Retiring and rollback are explicit and audited. `POST /v1/tm/rules/backtest` tries a candidate on the synthetic labelled book and returns an operating-point table.

## 8. What a result means
* `BELOW_ALERT` is **not** a clearance. `completeness.not_evaluated` lists rules that could not look.
* Alerts open one case per customer; closing needs two different people. The system never blocks a payment, files a report or clears anyone.
* Screening and Fraud Hunter status appear under `context`, separate from the transaction score.
* Narratives cite transactions (T1, T2...) and never decide.

## 9. Audit and replay
Every ingestion, rule change, evaluation and decision is written to the hash-chained audit trail (`GET /v1/audit`, auditor, MLRO or admin). `POST /v1/screenings/{id}/replay` and `POST /v1/tm/runs/{id}/replay` recompute a result from its original inputs.

## 10. Limits of this prototype
No real customer data. No payment-blocking latency promise. No ML anomaly model. Segment baselines and rule-performance dashboards are not built. Metrics from the synthetic book are own tests, not real-world detection rates.
