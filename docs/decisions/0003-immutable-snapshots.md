# ADR 0003: Immutable snapshots; absence is not delisting

**Status:** accepted, 4 Dec 2026

**Plain English:** every list download is stored as it was, never edited. A person vanishing from a download is treated as a possible data problem, not as a delisting.

**Decision:**
- Each authority's list is stored as an immutable snapshot. "Current" means the latest PUBLISHED snapshot.
- A screening records the exact snapshot IDs and policy version it used, so it can be replayed. This gives "what did we know at decision time" (system time). Valid time (`listed_on`, `delisted_on`) is kept from the source.
- A record that disappears without an explicit removal notice, or a record-count drop of more than 10%, puts the snapshot in QUARANTINE. Nothing is published and nobody is delisted.
- A named person can approve a quarantined snapshot after checking the authority's official notice (`lists approve`). Only then do the missing records become DELISTED, for that authority only.

**Why:** real official files usually drop delisted entries silently; a truncated download looks the same. Treating both as delisting would be a silent false clearance.

**Trade-off:** real list updates with removals need a human approval step. That is intended: it is the "validate official delisting" control.

**Later (M2):** proper bitemporal tables (valid_from/to + recorded_from/to per designation) when snapshots get large.
