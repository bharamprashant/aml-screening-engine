# Public use: what visitors can do, and what keeps it safe

**Plain English:** anyone can try the screening and the workflow. Visitors can't change the lists, can't see anyone else's data in a way that persists, and nothing they type into "Try it" is kept.

| Door | Who | Can do | Stores | Safeguards |
|---|---|---|---|---|
| `/` landing | anyone | read | nothing | — |
| `/try`, `POST /v1/sandbox/screenings` | anyone, no key | screen a name (+ optional DOB, nationality, type) against the official lists loaded on the server | **nothing** about the input (no customer, screening or audit row) | identifiers refused; 10 requests/min per client; disclaimer on every result |
| Playground (`/ui`, `/v1/...` with public keys) | anyone with the published keys | full workflow on fictional customers: screen, review, four-eyes, Assist, audit | until the nightly reset | analyst, reviewer and auditor keys only (no admin, no MLRO); separate tenant; wiped nightly by `lists-update` |
| Admin (lists, outages, tenants) | Prashant only | load or approve list versions, toggle sources, create tenants and keys | yes | private admin key, never published |

**Known risks and how they are handled**
- *Someone types a real person into the playground:* banner and privacy page ask not to; data is deleted within about 24 hours. If this is not acceptable, set `NEXUS_PUBLIC=0` and share keys privately instead.
- *Abuse or scraping:* per-client rate limits; free tier sleeps when idle; no bulk endpoint in the public sandbox.
- *Showing official list data publicly:* the system shows entries as published, with the authority and reference number, as the authorities' own search tools do. The UN declares no open licence for its list; confirm reuse terms before any commercial use (see `docs/sources/LICENCE_REGISTER.md`).
- *A match read as an accusation:* every result says it is not an allegation and not a compliance decision; corrections go to the publishing authority.

**Turn it on or off:** `NEXUS_PUBLIC=1` (set in `render.yaml`). Lists shown to the public: `NEXUS_PUBLIC_SOURCES` (default `UN,EU,OFAC`).
