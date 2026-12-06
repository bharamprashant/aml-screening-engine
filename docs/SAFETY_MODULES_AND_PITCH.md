# Why it is safe, how each module works, and how to pitch it

Plain language first. Where something is planned and not built, it says so. Never present a planned item as done.

---
## Part 1. Why this system is safe (and how to say it)

**One sentence:** it handles only public data and hashed identifiers, every action is checked by role and written to a tamper-evident log, no person or machine can quietly clear a risk, and the public demo keeps nothing.

### 1.1 Safe because of what it never holds
| Risk | What the system does | Proof you can show |
|---|---|---|
| Leaking customer personal data | Hosted version has **no real customer data**; only public sanctions lists and fictional customers | Privacy page; Try-it stores and logs nothing |
| Leaking identifiers (phone, email, IBAN, personnummer) | Stored only as **keyed hashes** (HMAC blind index, key per tenant) plus a masked form. Searchable, not readable | Test dumps the raw database file and asserts no input string appears |
| Stolen database | Hashes are useless without `NEXUS_MASTER_KEY`, which lives only in Render and GitHub secret stores | Key never in the repo |
| One customer seeing another's data | Every query is scoped to the tenant; a foreign object returns 404 | Isolation tests (screening and fraud) |

### 1.2 Safe because of who can do what
- Roles: analyst, reviewer, MLRO, auditor, admin. API keys are stored hashed.
- **Maker-checker:** the person who proposes "confirmed match" cannot be the one who finalises it.
- Auditors can read but not change anything.
- Fraud markers shared between organisations: only the contributor can resolve a dispute; other members never see who contributed.

### 1.3 Safe because the system cannot quietly hide risk
- If any required source failed, the answer is **SCREENING_INCOMPLETE**, never "no match".
- A truncated or broken list download is **quarantined**; nobody is delisted because a file was short.
- A delisting in one authority leaves the others active and opens a review task; nothing is closed automatically.
- A suppression ("not that person") is tied to the customer, the listing and the policy, and **lapses when any evidence changes**. There is no name whitelist.
- Fraud Hunter outputs a **referral for a human**, never an automatic decline (GDPR Article 22 concern).
- Assist (the summariser) cites evidence IDs, abstains when evidence is thin, cannot decide, and its output is validated; injected text is quoted, not obeyed.

### 1.4 Safe because it is provable afterwards
- **Hash-chained audit log:** each event contains the hash of the previous one; edits break the chain and the auditor page says so.
- **Immutable snapshots + replay:** re-run an old screening against the exact lists and policy of that day; the result is identical.
- Deterministic matching with **reason codes**; no black-box model decides.

### 1.5 Safe because the front door is hardened
- Public pages: rate limit (10 per minute per client), size and token caps, input length limits.
- Security headers (CSP, frame, referrer), no query logging on the sandbox.
- Official XML is untrusted input: parsed with `defusedxml`, size-capped.
- Registry lookups (Norway, Finland): fixed hosts only, company number validated by pattern before use, no redirects followed, response size capped, requires an API key.
- CodeQL scanning on every push; dependencies pinned; tests on every push (156 now).

### 1.6 What is NOT yet safe enough for real customers (say it)
Postgres row-level security, single sign-on (OIDC), retention and deletion jobs, key revocation tooling, external penetration test, formal DPIA, alerting and monitoring, SLA. Real customer data stays a stop-gate until these and a legal review are done. Fraud marker sharing between organisations also needs a lawful basis.

---
## Part 2. How each module works (plain English, then one technical line)

| # | Module | What it does | How | Code |
|---|---|---|---|---|
| 1 | **List ingestion** | Brings in the UN, EU and US sanctions lists every day | One adapter per list (formats differ); hash each record; compare with last snapshot; store only changes; tombstone removals | `nexus/adapters/`, `sources.py`, `lists-update.yml` |
| 2 | **Name search** | Finds listed people despite typos, other spellings, other scripts | Normalise → shortlist via index keys → tiered similarity scoring → reason codes | `amlscreen/` |
| 3 | **Evidence** | Decides what a name match means | Compares DOB, nationality, ID, country risk; contradicting verified facts lower risk, missing facts stay "unknown" | `nexus/evidence.py`, `reference.py` |
| 4 | **Screening and states** | Produces an answer an analyst can act on | Three axes (job health, candidate state, evidence); policy per tenant sets thresholds | `nexus/screening.py`, `policy.py` |
| 5 | **Cases and review** | Gets a human decision, with four eyes | Alerts become cases; maker-checker; reasons required; suppressions scoped and expiring | `nexus/cases.py` |
| 6 | **Monitoring** | Re-checks customers when a list changes | New or changed entries are matched against monitored customers; delistings open review tasks only | `nexus/monitoring.py` |
| 7 | **Replay and audit** | Proves what happened and why | Snapshots are immutable; replay recomputes; audit events are hash-chained | `nexus/audit.py` |
| 8 | **Assist** | Writes a short, cited case summary | Only from evidence items; every sentence cites an ID; a validator rejects verdict words and uncited claims | `nexus/assist.py` |
| 9 | **Fraud Hunter** | Flags applicants linked to known fraud | Hash identifiers → look up earlier applications → weighted link score, damping for common identifiers, household softening, 2-step ring walk, velocity, risk signals, shared markers | `nexus/fraud*.py` |
| 10 | **Company lookup (KYB)** | Checks a Norwegian or Finnish company in the open register | Fixed-host lookup, parses name, form, address, age, bankruptcy/winding-up flags; age feeds the fraud "young company" signal | `nexus/registry.py` |
| 11 | **Public demo** | Lets anyone try it safely | Stateless endpoints, rate limited, synthetic book for fraud | `nexus/public.py`, `fraud_demo.py` |
| 12 | **Tenancy and access** | Keeps customers apart and roles in line | Keys per user, roles, tenant-scoped queries | `nexus/api.py`, `db.py` |
| 13 | **Security layer** | Hardens every request | Headers, rate limit, caps | `nexus/security.py` |
| 14 | **Evaluation** | Measures quality honestly | Three name sets, real-list damage tests, fraud simulation, CI gates | `eval/`, `scripts/` |

Data flow in one breath: *lists come in daily → become immutable snapshots → a customer name is normalised and shortlisted → scored with reason codes → evidence decides the meaning → a case is created if needed → two people decide → everything is in the audit chain and can be replayed. Separately, an applicant's identifiers are hashed and linked to earlier applications to catch rings.*

---
## Part 3. What it covers and for whom

### 3.1 What it covers today
- **Sanctions screening** against UN, EU and US OFAC lists, with typo, sound-alike and script tolerance, evidence-based explanation, review workflow, monitoring and audit.
- **Fraud linking** across applications (shared phone, email, account, device, address, company, directors) with referral reasons.
- **Nordic company lookup** (Norway, Finland) for KYB basics.
- **Swedish and English** analyst UI and an API.

### 3.2 What it does not cover yet (be clear with customers)
PEP and relatives data, adverse media, beneficial-owner data (licensed sources), transaction monitoring, payment screening, Swedish company register (needs registry account), certified production hosting. Where licensed content is needed, the product is designed to plug it in (the adapter pattern), not to replace the provider.

### 3.3 Who it is useful for
| Customer | Their pain | What they get |
|---|---|---|
| **Banks and payment companies (compliance, AML team)** | Too many false alerts; hard to explain decisions to the regulator | Evidence-based alerts, reason codes, four-eyes, replay for audits |
| **Fintech lenders and neobanks** | Fast onboarding with fraud and sanctions risk | Fast screening, policy that can close a clearly different person only on verified evidence, fraud referrals |
| **KYC and identity providers (like Verified)** | Offering screening and fraud signals inside an onboarding flow | An API and evidence model that sits beside BankID verification |
| **MLRO / compliance officers** | Proving control to FI and auditors | Tamper-evident audit, deterministic results, change monitoring |
| **Fraud and risk teams** | Rings reusing details across applications | Link analysis with privacy-safe hashing; shared markers inside governed groups |
| **Program and product owners in regulated firms** | Need visibility of how screening behaves | Metrics (hit rate, false alerts, time to decide) and a documented evaluation |

---
## Part 4. The customer pitch

### 4.1 Thirty-second version
"Sanctions and fraud checks are where onboarding slows down and where analysts burn time on false alerts. AML Nexus catches misspelled and transliterated names that simple matching misses, shows the analyst exactly why a name was flagged, and keeps a tamper-evident record of every decision for your auditor. A second module links applications that share phone, bank account or device details, so rings show up early. It is built so a person always decides, and it never stores customer identifiers in readable form."

### 4.2 Two-minute version (problem, solution, proof, safety, next step)
1. **Problem.** Regulators expect you to catch listed names, including spelling variants. Simple matching misses variants or floods you with namesakes. Analysts cannot easily show a regulator why they cleared a name. Fraud rings reuse the same phone, account or address across applications and are found too late.
2. **Solution.** Daily-updated UN, EU and US lists, stored as versioned snapshots. Tolerant name matching with reason codes. Evidence (date of birth, nationality, ID) decides what a match means. Four-eyes review. Alerts when a list changes. Fraud Hunter links applications by privacy-safe hashes and refers risky ones to a person.
3. **Proof.** On the real lists, every sampled listed person was found, including typos and names in other scripts; false alerts were low in our tests. We show the results and the limits, and we measure on your data before you commit. (Own tests, public data: say so.)
4. **Safety.** No customer data in the demo; identifiers hashed; every action role-checked and audit-chained; no automatic clearance or decline; results can be replayed for auditors.
5. **Next step.** A pilot on a sample of your historical screenings: we measure false-alert rate and recall against your analysts' decisions, set thresholds with your compliance officer, and report weekly.

### 4.3 What to say when a customer pushes back
- "How accurate is it?" → "On public lists with our own tests, strong. On your data, unknown until we measure; that is the pilot."
- "Is it certified?" → "No. It is a working product proof; certification and security review come before real customer data."
- "Why not our current vendor?" → "Keep the licensed data you buy; this improves matching, explanation and workflow around it."
- "GDPR?" → "Public list data only in the demo; identifiers hashed; real use needs a DPIA and retention rules, which we do with you."
- "Will it auto-decline people?" → "No. A person decides."

### 4.4 Demo path for a customer (7 minutes)
Try-it with a typo and an Arabic-script name → same name different person (evidence changes the state) → four-eyes review → list change creates a review task → replay and audit → Fraud demo (ring HIGH, family CLEAR) → limits slide.
