# AML Nexus: every option, how to run it, and test records

Live site: https://aml-nexus.onrender.com (first load can take 30 to 60 seconds). Everything below is a prototype on public lists and fictional customers. Do not type real people's details.

How to read each entry: **Objective** (why it exists) · **What it does** (brief) · **Open it** · **Run it** · **Sample records** · **What good looks like**.

---
## 1. Landing page `/`
- **Objective:** orient a visitor in ten seconds.
- **What it does:** four cards: Try it, Playground, API, Fraud Hunter. Shows the four rules (similarity is not identity; never a false "clear" when a list is down; delistings are per authority; people decide, the AI only drafts).
- **Open it:** https://aml-nexus.onrender.com
- **Run it:** click a card. **Good:** all four links open.

## 2. Try a screening `/try` (no login, stores nothing)
- **Objective:** let anyone test name matching against the real UN, EU and OFAC lists in one minute.
- **What it does:** screens one name (optional date of birth, nationality, person or organisation) and shows the state, each candidate, the list it came from, the reason codes and the evidence. Identifiers are refused. Nothing is saved or logged. Limit 10 runs a minute per visitor.
- **Open it:** https://aml-nexus.onrender.com/try
- **Run it:** type a name, optionally add DOB (YYYY or YYYY-MM-DD) and nationality (two letters), press Run. Or click an example.
- **Sample records:**

| Test | Name | DOB / nationality | Type | Expect |
|---|---|---|---|---|
| Exact | Osama bin Laden | | person | Alert, name only: INSUFFICIENT_INFORMATION (OFAC and EU entries; not on the loaded UN list) |
| Spelling variant | Usama Bin Ladin | | person | Match, reason TRANSLIT_VARIANT or FUZZY_SPELLING |
| Word order | Ladin Usama Bin | | person | Match, reason TOKEN_REORDER |
| Evidence agrees | Kim Jong-un | 1984-01-08 / KP | person | Strong match, DOB evidence positive |
| Same name, wrong DOB | Osama bin Laden | 1990-03-03 | person | Likely different person (DOB contradiction) |
| Common name | John Smith | | person | Few or weak candidates, insufficient information |
| Organisation | Wagner Group | | organisation | Match on organisation |
| Clean Swedish | Erik Johansson | 1978-06-14 / SE | person | No match found |
| Clean Swedish company | Nordisk Verkstad AB | | organisation | No match found |
| Well-known | Vladimir Putin, Sergei Lavrov, Alexander Lukashenko, Bashar al-Assad, Yevgeny Prigozhin | | person | Match (EU and US lists) |
| Scripts | Putin / Poutine / Путин Владимир | | person | Same person found in three forms |
| Banks and companies | Sberbank, VTB Bank, Rosneft, Sovcomflot, Nord Stream 2 AG | | organisation | Match (depends on lists loaded) |
| Typo | Sberbnak | | organisation | Match despite typo |
- **Good looks like:** a state label, a list per candidate, reason codes, and an evidence panel that changes when you add DOB or nationality. If the page shows SCREENING_INCOMPLETE, a list is not loaded; that is the system refusing to say "clear".

## 3. Public sandbox API `POST /v1/sandbox/screenings`
- **Objective:** show integrators the same screening as JSON, no key.
- **Run it:**
```bash
curl -s -X POST https://aml-nexus.onrender.com/v1/sandbox/screenings \
  -H 'content-type: application/json' \
  -d '{"name":"Usama Bin Ladin","entity_type":"person"}'
```
Verified-style fields also work: `{"firstName":"Samir","lastName":"Example","birthDate":"1979-05-12"}`.
- **Good:** JSON with `outcome`, `job_health`, `candidates`, `stored: false`.

## 4. Playground (sign in, fictional customers, resets nightly)
- **Objective:** show the whole analyst workflow: alerts, evidence, four-eyes review, audit.
- **Open it:** https://aml-nexus.onrender.com/ui/login → click **Sign in as analyst** (or reviewer, auditor). Keys if typed: `playground-analyst`, `playground-reviewer`, `playground-auditor`.
- **Seeded customers (screened against synthetic and real lists):**

| Ref | Name | DOB / nationality | Expect |
|---|---|---|---|
| P-1 | Samir Example | 1979-05-12 / SY, passport SY N0012345 | Strong match pending review (name, DOB, nationality, ID all agree) |
| P-2 | Samir Example | 1994-02-03 (verified) / SE | Likely different person (verified DOB differs) |
| P-3 | Sameer Exampel | none | Retrieved despite spelling, insufficient information |
| P-4 | Erik Exempelsson | 1968-02-02 / SE | No match |
| P-5 | Anna Andersson | 1990-01-01 / SE | No match |

### 4a. Dashboard `/ui`
- **Objective:** one place to see open work. **Shows:** list health (each source and its freshness), open cases, recent screenings. **Good:** source rows say a status, not an error.

### 4b. Screen `/ui/screen` (analyst, reviewer, MLRO, admin)
- **Objective:** screen a new customer and keep it. **Run it:** customer ref (any, e.g. `T-100`), type, name, optional DOB, tick "DOB verified" if it came from a trusted source, nationality, optional identifier (type, issuer, value, "verified"). Identifiers are stored only as a keyed hash plus a masked form.
- **Try these:**
  - `T-100` Aleksandr Kuzmin-Petrov, DOB 1966, RU → matches the synthetic UN and EU entries.
  - `T-101` Alexander Kuzmin, DOB 1966-04-04 verified, RU → alias match, evidence agrees.
  - `T-102` Baltic Crescent Shipping AB, organisation → matches the synthetic EU entry; add org_number SE 000000-0000 to see an identifier match.
  - `T-103` Åsa Lindström-Öberg, DOB 1971-08-30, SE → accent handling, matches the synthetic EU entry.
  - `T-104` Vladimir Putin → matches real lists.
- **Good:** you land on a screening page showing outcome, per-source health and candidates.

### 4c. Screening detail `/ui/screenings/{id}`
- **Objective:** explain one result. **Shows:** three axes (job health, candidate state, evidence), reason codes, the list version used, and an Assist summary that cites evidence IDs. **Good:** every sentence of Assist cites an ID; if only the name is known, Assist says it abstains.

### 4d. Case and decision `/ui/cases/{id}`
- **Objective:** four-eyes review. **Run it:** as analyst open the P-1 case, choose CONFIRMED_MATCH, write a reason, submit. Status becomes PENDING_SECOND_REVIEW. Try again as the same user: refused. Sign out, sign in as reviewer, confirm: status CLOSED.
- On P-2 choose FALSE_POSITIVE with a reason: this creates a scoped suppression. Re-screen P-2: result says suppressed. Change P-2's nationality and re-screen: the alert returns (the suppression lapsed).

### 4e. Audit trail `/ui/audit` (auditor, MLRO, admin)
- **Objective:** prove who did what. **Shows:** every event with its hash link. **Good:** the page says the chain is intact.

### 4f. Language switch (top right): Swedish and English.

## 5. Fraud Hunter demo `/fraud-demo` (no login, stores nothing)
- **Objective:** show how linking applications finds rings without storing readable identifiers.
- **What it does:** compares what you enter with a fictional book of about 150 applications and 8 fraud rings. Shows score, band (CLEAR, LOW, MEDIUM, HIGH), reasons, damped common identifiers, and the limits.
- **Open it:** https://aml-nexus.onrender.com/fraud-demo
- **Run it:** click a preset, then Run. Or fill fields yourself.
- **Presets:**

| Preset | What it shows | Expect |
|---|---|---|
| Bank account reused | Applicant uses an IBAN seen on a ring | HIGH |
| Same device as a group | Device farm | HIGH |
| Phone and address shared | Synthetic identity | HIGH |
| Family at same address | Same surname, same address | CLEAR (household softening) |
| Registered-agent address | Company at a busy shared address | CLEAR (damped as common) |
| Disposable email, young company, high-risk country | Zeta Trading, mailinator email, 40 days old, KE | LOW (indicators, not a fraud finding) |
| Clean new applicant | Nothing shared | CLEAR |
- **Good looks like:** HIGH presets list the shared identifier and the ring size; the family and agent presets explain why they were not raised.

## 6. API docs `/docs` and `/openapi.json`
- **Objective:** interactive reference for integrators. **Open it:** https://aml-nexus.onrender.com/docs. **Run it:** expand an endpoint; public ones (`/health`, `/v1/sandbox/...`, `/v1/sandbox/fraud`) can be tried without a key. **Good:** styled page with expandable endpoints (fixed in commit 3c28073; redeploy first).

## 7. Authenticated API (analyst, reviewer, MLRO, admin keys)
Use the playground keys for screening routes; fraud and company routes need a key of a tenant with the role.
| Route | Objective | Run it |
|---|---|---|
| `POST /v1/screenings` | Screen and store a customer | body: `customer_ref`, `name`, optional `dob`, `nationality`, `identifiers` |
| `GET /v1/screenings/{id}`, `POST .../replay` | Show or replay a past result on the original lists | replay returns `identical: true` |
| `GET /v1/cases`, `POST /v1/cases/{id}/decisions` | Work the queue | decision plus reason |
| `GET /v1/sources`, `/v1/policy` | See list health and policy | |
| `GET /v1/audit` | Read audit events | auditor or admin |
| `POST /v1/fraud/assessments` | Assess and store an application | `{"customer_ref":"A1","phone":"+46 70 123 45 67","iban":"GB82 WEST 1234 5698 7654 32","email":"x@example.org","name":"Test Person"}` |
| `POST /v1/fraud/applications/{ref}/outcome` | Mark CONFIRMED_FRAUD or CLEARED, optionally contribute markers to a group | `{"status":"CONFIRMED_FRAUD","contribute_group":"g1","reason":"MULE_ACCOUNT"}` |
| `POST /v1/fraud/markers/{id}/dispute`, `/resolve` | Dispute a shared marker; contributor resolves | |
| `GET /v1/companies/NO/923609016` | Look up a Norwegian company (Equinor) | key required; Finnish example `FI/0112038-9` (Nokia) |
Fraud two-step test: assess application `A1` with phone X, mark it CONFIRMED_FRAUD, then assess `A2` with the same phone: expect a reason pointing to confirmed fraud.

## 8. Admin and operations (run locally with demo keys)
Local setup: `make install`, `make dev`, open http://127.0.0.1:8000, keys `demo-nordbank-anna` (analyst), `-bilal` (reviewer), `-maja` (MLRO), `-olof` (auditor), `-admin` (admin). Tenant `lendr` works the same way.
| Option | Objective | Run it |
|---|---|---|
| Load a list snapshot | Add or update a list | `POST /v1/admin/snapshots` then `.../approve` |
| EU delisting | Show per-authority delisting | load `eu_v2_delisting()` (see `docs/DEMO_SCRIPT.md` step 4): UN stays active, a review task opens |
| Truncated download | Show quarantine | load `eu_v2_truncated()`: quarantined, nobody delisted |
| Source outage | Show no false "clear" | `POST /v1/admin/sources/MOCK-PEP/availability` with `{"available": false}`, then screen Anna Andersson: SCREENING_INCOMPLETE |
| Fraud group membership | Allow marker sharing | `POST /v1/admin/fraud/groups/g1/members/{tenant}` |
| Daily list update | Keep real lists current | GitHub Action `lists-update` (04:23 UTC) |
| Playground reset | Clean the demo | `python -m nexus playground-reset` |

## 9. Quality checks (prove it works)
| Command | Objective | Expect |
|---|---|---|
| `pytest -q` | All tests | 158 passed, 1 skipped |
| `make eval` | Name-matching evaluation on a synthetic gold set | engine 100% recall, 3 false alerts (synthetic, same author) |
| `python scripts/eval_names.py` | Name-variant sets | dev 1484/1484, hold-out 97/100 on the fresh set |
| `python scripts/eval_fraud.py` | Fraud simulation | later ring members about 85%, benign false alerts under 1%, first member 0% |
| GitHub Action `real-lists` | Real-list parse counts, self-retrieval, speed, damage test | 200/200 per list, median 70 to 150 ms |

## 10. Ten-minute test route (do this once before the interview)
1. `/try`: Putin, Poutine, Путин Владимир (one person, three forms).
2. `/try`: Kim Jong-un with DOB 1984-01-08 and KP, then with 1990-01-01.
3. `/try`: Erik Johansson 1978-06-14 SE (no match).
4. Playground as analyst: open P-1, confirm; sign in as reviewer; finalise.
5. Playground: P-2 false positive; re-screen; change nationality; re-screen.
6. Auditor: `/ui/audit`, chain intact.
7. `/fraud-demo`: mule preset (HIGH), family preset (CLEAR).
8. `/docs`: expand `POST /v1/sandbox/screenings`, Try it out.
If a step fails, note the step and the message; do not improvise on stage.

---
## 11. Verified Assist (the AI case summary from my proposal) and how to demo it
- **Objective:** Phase 1 of my Verified proposal: a case-file copilot that drafts the rationale so the reviewer decides faster, with every statement traceable.
- **What exists:** `nexus/assist.py`. For each candidate it writes a short summary where every sentence cites evidence IDs (E1, E2, ...), names contradictions, suggests a next step, and drafts the reason text the reviewer can edit. It never decides, clears, confirms or files anything. It abstains when only the name is known or the evidence conflicts, and says why. Untrusted text (customer or list data) is quoted as data. A validator rejects verdict words and uncited claims.
- **Honest status:** the engine today is a deterministic template (no AI model, no network). An LLM can be added behind the same validator; it must pass the grounding tests. Phase 2 (policy to configuration) and Phase 3 (regulator reporting drafts) are not built.
- **Where to see it:** Playground, sign in as analyst → open the P-1 case (`/ui/cases/{id}`) → the "Assist" card above the decision form. The reason box is pre-filled with Assist's draft.
- **Demo run (3 minutes):**
  1. P-1 Samir Example (DOB, nationality and passport all agree): Assist summarises the four agreeing evidence items with IDs and suggests confirming through four-eyes review.
  2. P-2 Samir Example 1994, verified DOB: Assist points to the contradicting DOB and why it lowers risk.
  3. P-3 Sameer Exampel (name only): Assist abstains: "only the name could be compared".
  4. Edit the pre-filled reason, submit as analyst, then finish as reviewer. Say: "Assist drafts, people decide."
- **Mapping to the proposal:** pre-assembled evidence (done: screening hits and evidence; company data via the Norway/Finland lookup), drafted rationale (done), every statement linked to its source (done), draft-only with human approval (done), audit log (done), evaluation set from real closed cases and shadow mode (not done, needs partner data).
