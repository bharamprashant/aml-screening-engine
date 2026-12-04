# Governance: who decides what

Screening software only proposes matches. People decide. This file sets out the controls the code enforces, and the ones it leaves to the operator.

## Controls enforced in code

| Control | Where | What happens if it is broken |
|---|---|---|
| Nothing at or above the client's review threshold is auto-cleared | `engine.py` | Not possible: the outcome is computed from the threshold |
| A conservative client can forbid DOB/nationality evidence from clearing a strong name match | `ClientPolicy.dob_mismatch_can_clear`, code `HELD_FOR_REVIEW` | The score is floored at the review threshold |
| Every reviewer decision names the reviewer and gives a reason of at least 15 characters | `workflow.decide` | Refused |
| A `STRONG_MATCH` closes only when two **different** reviewers agree (four-eyes) | `workflow.decide` | First decision → `PENDING_SECOND_REVIEW`; same person again → refused; disagreement → `ESCALATED` |
| A closed case cannot be changed | `workflow.decide` | Refused |
| A cleared false positive stays cleared only while the customer data **and** the list entry are unchanged | suppressions keyed by content fingerprints | Any change re-raises the hit as a new case |
| Repeat screening does not open duplicate cases | `workflow._existing_case` | Existing case reused, `case_deduplicated` logged |
| Every decision records the list version and policy version it was made under | `ScreeningDecision` | A past decision can be explained against the exact list and thresholds in force |
| Every screening, case and review is written to a hash-chained log | `audit.py` | `python -m amlscreen audit verify` reports the first broken line |

## Left to the operator (out of scope here)

- **Anchoring the audit log.** The chain makes edits evident, not impossible: anyone with write access can rewrite the whole file. Production systems store the head hash in WORM storage or a separate system.
- **Identity of reviewers.** The reviewer name is whatever the caller passes. A real deployment takes it from authenticated sessions and enforces roles (analyst vs. MLRO).
- **What happens after `CONFIRMED` or `ESCALATED`.** Freezing, refusing onboarding and regulatory reporting (for example STR/SAR filing) belong to the institution's procedures, not to this engine.
- **Threshold sign-off.** Changing `config/clients.json` changes the policy version, which is logged, but approving the change is a governance step (model risk / compliance sign-off), not a code step.
- **List freshness.** Re-screening runs when it is given a new list version. Fetching official lists on schedule and alerting when a download fails is the operator's job.
