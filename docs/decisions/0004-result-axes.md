# ADR 0004: Three separate result axes

**Status:** accepted, 4 Dec 2026

**Plain English:** "did the check run properly?", "what does the evidence say?" and "what did a person decide?" are three different questions, so they are three different fields.

- **Job health:** COMPLETE or SCREENING_INCOMPLETE, with each source's status (OK, OK_LAST_KNOWN_GOOD, SOURCE_UNAVAILABLE, DATA_STALE).
- **Candidate state:** STRONG_MATCH_PENDING_REVIEW, POTENTIAL_MATCH, INSUFFICIENT_INFORMATION, LIKELY_DIFFERENT_PERSON.
- **Decision:** CONFIRMED_MATCH or FALSE_POSITIVE (or ESCALATED), made by people, or by an approved, logged policy rule that needs *verified* contradicting evidence.
- **Outcome** for the caller: NO_MATCH_FOUND (only with COMPLETE job health), ALERT, or SCREENING_INCOMPLETE.

`LIKELY_DIFFERENT_PERSON` is an addition to the prompt's list: contradicting evidence is shown and routed, never hidden.
