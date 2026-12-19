"""Human-friendly OpenAPI: plain-language summaries, who can call what, a curl example and a sample body for every route.

Applied after the routes exist (see create_app), so route code stays untouched. This is what /docs and /redoc show."""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi

BASE = "https://aml-nexus.onrender.com"

DESCRIPTION = f"""
**AML Nexus** is an anti-money-laundering (AML) system: explainable sanctions screening against the official UN, EU and US (OFAC)
lists, a review workflow with four-eyes decisions and an audit trail, fraud-linking between applications, and open company
lookups for Norway and Finland. A prototype on public lists and fictional customers. Not certified, not production-ready.

### Start in 60 seconds (no key needed)
```bash
curl -s -X POST {BASE}/v1/sandbox/screenings -H 'content-type: application/json' \\
  -d '{{"name":"Usama Bin Ladin","entity_type":"person"}}'
```
Scroll to **1. Start here** and press *Try it out* on any route marked *public*.

### Try the full API with a free key
1. Press **Authorize** (top right of this page).
2. Paste `playground-analyst` (or `playground-reviewer`, `playground-auditor`). These keys are public on purpose and only reach a fictional playground that is wiped nightly.
3. Press *Try it out* on any route below. Routes with a padlock need this key.

### How a screening works (read this once)
1. `POST /v1/screenings` with a customer. You get a **screening** with an **outcome** and **candidates** (possible list matches).
2. Each candidate has a **state** (for example `STRONG_MATCH_PENDING_REVIEW`, `LIKELY_DIFFERENT_PERSON`, `INSUFFICIENT_INFORMATION`), **evidence** items (E1, E2 ...) and **listings** (which authority, which programme, still active or delisted).
3. A candidate that needs a person becomes a **case**. Work it with `GET /v1/cases` and `POST /v1/cases/{{id}}/decisions`. Two different people must confirm a match.
4. Everything is written to a hash-chained **audit log** (`GET /v1/audit`) and any screening can be **replayed** on the original lists.

### Rules every integrator should know
- If a required list is unavailable or stale, the outcome is **`SCREENING_INCOMPLETE`**, never "no match". Treat it as "try again later".
- Name similarity is not identity: add date of birth, nationality or an identifier and the evidence changes the state.
- A person decides. The API never clears or declines anyone automatically.
- Identifiers (passport and similar) are stored only as keyed hashes plus a masked form.
- Errors: `401` missing or wrong key, `403` your role may not do this, `404` not found (also for another tenant's objects), `422` the request body is invalid, `429` too many requests (public routes: 10 a minute per visitor; keyed routes: 120 a minute), `502` an outside register is unavailable.
- Send an `Idempotency-Key` header on `POST /v1/screenings` so a retry returns the same screening.

### Integrating
See the integration guide (docs/INTEGRATION_GUIDE.md in the repository) for idempotency, batch reconciliation, errors and retries, corrections and reversals, and what a result means.

### Roles
`analyst` screens and proposes · `reviewer` is the second pair of eyes · `mlro` (compliance officer) can also approve and read the audit trail · `auditor` reads only · `admin` manages lists and settings.
"""

TAGS = [
    {"name": "1. Start here (public, no key)", "description": "Try the engine immediately. Nothing you send is stored. Rate limited."},
    {"name": "2. Screening", "description": "Screen a customer against the lists and read or replay results. Needs an API key."},
    {"name": "3. Review and decisions", "description": "Cases and four-eyes decisions. Needs an API key."},
    {"name": "4. Fraud Hunter", "description": "Link applications that share identifiers, record outcomes, and share markers inside governed groups."},
    {"name": "5. Company lookup", "description": "Open company registers: Norway (Brreg) and Finland (PRH)."},
    {"name": "6. Lists, policy and audit", "description": "What data the system holds, how your organisation is configured, and who did what."},
    {"name": "7. Administration", "description": "Admin only: load list snapshots, approve quarantined snapshots, mark a source unavailable, manage fraud groups."},
]

TAGS.insert(5, {"name": "5b. Transaction monitoring (Nexus Monitor)", "description": "Send transactions, run governed rules, review alerts as cases. Retrospective monitoring on synthetic or your own data. Never blocks a payment and never files a report."})
TAGS.insert(5, {"name": "3b. Mock filing (simulation)", "description": "Draft a suspicious-activity report from a case, run pre-submission checks, approve it with a second person, 'submit' it and read the mock receipt. SIMULATION ONLY: nothing is ever sent to any authority."})
T1, T2, T3, T4, T5, T6, T7 = [t["name"] for t in TAGS if t["name"][0] in "1234567" and t["name"][1] == "."]
TAGS.insert(6, {"name": "3c. Assist governance", "description": "How reviewers' decisions compare with Assist's lean, how often the draft reason was used, tool-call counts and latency, and quoted answers from Nexus's own governance notes. Read-only. **Model Context Protocol:** the same read-only tools are served at `POST /mcp` (JSON-RPC 2.0, stateless; tools: screen_name, list_open_cases, get_case, get_evidence, verify_audit_chain, ask_policy, investigate_case). No tool decides or writes. Add `https://<host>/mcp` as a custom connector in a Claude client. See docs/MCP.md."})
AG = TAGS[6]["name"]
TM = next(t["name"] for t in TAGS if t["name"].startswith("5b."))
MF = next(t["name"] for t in TAGS if t["name"].startswith("3b."))
SCREEN_EX = {"customer_ref": "C-1001", "entity_type": "person", "name": "Samir Example", "dob": "1979-05-12", "dob_verified": False,
             "nationality": "SY", "identifiers": [{"type": "passport", "issuer": "SY", "value": "N0012345", "verified": True}], "monitor": True}

META: dict[tuple[str, str], dict] = {
    ("GET", "/health"): dict(tag=T1, summary="Is the service up?", auth=False, description="""
**What it does:** returns `{"status":"ok"}`. Use it for uptime checks.
**Who:** anyone. **Note:** the free server sleeps when idle, so the first call can take up to a minute.
```bash
curl -s %s/health
```""" % BASE),
    ("POST", "/v1/sandbox/screenings"): dict(tag=T1, summary="Screen a name without a key (public)", auth=False,
        example={"name": "Usama Bin Ladin", "entity_type": "person", "dob": "1990-03-03", "nationality": "SA"}, description="""
**What it does:** screens one name against the official UN, EU and OFAC lists loaded on this server and returns the outcome, candidates, evidence and reason codes. **Nothing is stored or logged.**
**Who:** anyone. Please do not send real people's data. Limit: 10 requests a minute per visitor.
**Body:** `name` (required), `entity_type` (`person` or `organisation`), optional `dob` (`YYYY` or `YYYY-MM-DD`) and `nationality` (two letters). Also accepted: `firstName`, `lastName`, `birthDate`.
```bash
curl -s -X POST %s/v1/sandbox/screenings -H 'content-type: application/json' \\
  -d '{"name":"Kim Jong-un","dob":"1984-01-08","nationality":"KP"}'
```
**Read the answer:** `outcome` (overall), `job_health` (were all lists available), `candidates[].state`, `candidates[].evidence`, `candidates[].listings`, and `candidates[].assist` (the cited summary and what a reviewer should check next). Try: a spelling variant, then add a wrong date of birth and see the state change.""" % BASE),
    ("POST", "/v1/sandbox/fraud"): dict(tag=T1, summary="Fraud-link check on a fictional book (public)", auth=False,
        example={"name": "Test Person", "phone": "+46 70 555 01 99", "email": "new.person@example.org", "iban": "SE22000000000000071952034", "country": "SE"}, description="""
**What it does:** compares what you send with a fictional book of applications and fraud rings, and returns a score, a band (`CLEAR`, `LOW`, `MEDIUM`, `HIGH`) and the reasons. Nothing is stored.
**Who:** anyone. Limit: 10 a minute. See the visual version at `/fraud-demo` with ready-made examples.
```bash
curl -s -X POST %s/v1/sandbox/fraud -H 'content-type: application/json' -d '{"iban":"SE22000000000000071952034","country":"SE"}'
```
**Read the answer:** `reasons[]` (each with a code and weight), `common_identifiers` (shared details that were ignored on purpose, like a busy office address), `limits` (what this check cannot see). The result is a referral for a human, never a decision.""" % BASE),

    ("POST", "/v1/screenings"): dict(tag=T2, summary="Screen a customer and keep the result", auth=True, example=SCREEN_EX, description="""
**What it does:** screens a customer against every list your organisation requires, stores the customer and the result, opens a **case** when a person must review, and (if `monitor` is true) re-checks the customer whenever a list changes.
**Who:** analyst, reviewer, mlro, admin.
**Body:** `customer_ref` (your own id), `entity_type`, `name`, optional `dob`, `dob_verified` (true only if checked against an ID or eID), `nationality`, `identifiers[]` (`type`: passport, national_id, org_number or lei; `issuer`; `value`; `verified`), `monitor`.
**Header:** `Idempotency-Key` (optional) makes a retry return the same screening.
```bash
curl -s -X POST %s/v1/screenings -H 'X-API-Key: playground-analyst' -H 'content-type: application/json' \\
  -H 'Idempotency-Key: onboarding-C-1001' -d '{"customer_ref":"C-1001","name":"Samir Example","dob":"1979-05-12","nationality":"SY"}'
```
**Read the answer:** `outcome` and `job_health` first (if `SCREENING_INCOMPLETE`, a list was down or stale: retry later), then each candidate's `state`, `evidence`, `listings` and its `assist` block (the evidence-cited summary and suggested next step; it never decides). Passports and other identifiers are never returned in clear.""" % BASE),
    ("GET", "/v1/screenings/{sid}"): dict(tag=T2, summary="Fetch a past screening", auth=True, description="""
**What it does:** returns a stored screening exactly as it was produced. **Who:** any role in your organisation. `sid` comes from the create response. Other organisations' ids return `404`.
```bash
curl -s %s/v1/screenings/SCREENING_ID -H 'X-API-Key: playground-analyst'
```""" % BASE),
    ("POST", "/v1/screenings/{sid}/replay"): dict(tag=T2, summary="Replay a screening on the original lists", auth=True, description="""
**What it does:** re-runs an old screening against the list versions and policy that were current at the time, and tells you whether the result is identical. This is how you prove to an auditor why a decision was made, even after the lists changed. **Who:** any role in your organisation.
```bash
curl -s -X POST %s/v1/screenings/SCREENING_ID/replay -H 'X-API-Key: playground-auditor'
```
**Read the answer:** `identical: true` means the same input and lists give the same output.""" % BASE),

    ("GET", "/v1/cases"): dict(tag=T3, summary="List your review cases", auth=True, description="""
**What it does:** lists the cases that need a person, newest first, each with its items and their state. Filter with `?status=` (for example `OPEN`, `PENDING_SECOND_REVIEW`, `CLOSED`). **Who:** any role.
```bash
curl -s '%s/v1/cases?status=OPEN' -H 'X-API-Key: playground-analyst'
```""" % BASE),
    ("GET", "/v1/cases/{cid}"): dict(tag=T3, summary="Open one case with its evidence and Assist summary", auth=True, description="""
**What it does:** returns the case, each candidate's evidence and listings, and an **Assist** summary: a short text where every sentence cites evidence ids (E1, E2 ...), plus a drafted reason you can edit. Assist never decides. It abstains when only a name is known. **Who:** any role.
```bash
curl -s %s/v1/cases/CASE_ID -H 'X-API-Key: playground-analyst'
```""" % BASE),
    ("POST", "/v1/cases/{cid}/decisions"): dict(tag=T3, summary="Decide one candidate (four-eyes)", auth=True,
        example={"entity_ref": "SYN:samir-example", "action": "CONFIRMED_MATCH", "reason": "Name, date of birth, nationality and passport all agree with the UN entry."},
        description="""
**What it does:** records a decision on one candidate of the case. `action` is `CONFIRMED_MATCH`, `FALSE_POSITIVE` or `ESCALATE`. A confirmed match needs a **second, different person** to confirm it. A false positive creates a **scoped suppression** that ends automatically if the customer's details or the listing change.
**Who:** analyst proposes; reviewer, mlro or admin gives the second approval. The same user cannot do both (`403`).
**Body:** `entity_ref` (from the case item), `action`, `reason` (required, say what you checked).
```bash
curl -s -X POST %s/v1/cases/CASE_ID/decisions -H 'X-API-Key: playground-analyst' -H 'content-type: application/json' \\
  -d '{"entity_ref":"SYN:samir-example","action":"CONFIRMED_MATCH","reason":"Name, DOB, nationality and passport agree."}'
```""" % BASE),

    ("POST", "/v1/fraud/assessments"): dict(tag=T4, summary="Assess an application for fraud links", auth=True,
        example={"customer_ref": "APP-5001", "name": "Anna Berg", "entity_type": "person", "phone": "+46 70 123 45 67", "email": "anna.b@example.org",
                 "address": "Parkgatan 9, 41105 Göteborg", "iban": "GB82 WEST 1234 5698 7654 32", "device_id": "dev-ab12", "ip": "203.0.113.7", "country": "SE"},
        description="""
**What it does:** normalises the details you send, turns them into keyed hashes (the raw values are never stored), looks for earlier applications that share them, and returns a **score**, a **band** (`CLEAR`, `LOW`, `MEDIUM`, `HIGH`), an **action** (`REFER_FOR_REVIEW`, `NOTE_ONLY`, `NONE`) and **reasons**. It also checks shared fraud markers from groups your organisation belongs to.
**Who:** analyst, reviewer, mlro, admin. **Result is a referral for a person, never a decision.**
**Body:** `customer_ref` (your id, unique), optional `name` (only the last word is used, as a household hint, and never stored), `phone`, `email`, `address`, `iban`, `device_id`, `ip`, `company_no`, `directors[]`, `country`, `company_age_days`, `entity_type`, `sanctions_outcome` (pass the outcome of a name screening to add it as a signal).
```bash
curl -s -X POST %s/v1/fraud/assessments -H 'X-API-Key: playground-analyst' -H 'content-type: application/json' \\
  -d '{"customer_ref":"APP-5001","phone":"+46 70 123 45 67","iban":"GB82 WEST 1234 5698 7654 32"}'
```
**Read the answer:** `reasons[]` explains each point added; `common_identifiers` lists shared details deliberately ignored (busy office address); `limits` states what this cannot detect (a first-time fraudster with a clean footprint).
**Playground note:** assessments you send with a public key are visible to other visitors' playground only as hashes, and are not meant for real data.""" % BASE),
    ("POST", "/v1/fraud/applications/{ref}/outcome"): dict(tag=T4, summary="Record the outcome and optionally share markers", auth=True,
        example={"status": "CONFIRMED_FRAUD", "contribute_group": "g1", "reason": "MULE_ACCOUNT"}, description="""
**What it does:** after an investigation, mark the application `CONFIRMED_FRAUD` or `CLEARED`. Confirmed fraud makes later applications that share its details score higher. If you name a `contribute_group` your organisation belongs to, its identifiers are shared as **markers** with that group (36 months, then they expire). `reason` is one of `CONFIRMED_FRAUD`, `MULE_ACCOUNT`, `SYNTHETIC_IDENTITY`, `ACCOUNT_TAKEOVER`.
**Who:** reviewer, mlro, admin. `403` if you are not in the group.
```bash
curl -s -X POST %s/v1/fraud/applications/APP-5001/outcome -H 'X-API-Key: KEY' -H 'content-type: application/json' \\
  -d '{"status":"CONFIRMED_FRAUD","contribute_group":"g1","reason":"MULE_ACCOUNT"}'
```""" % BASE),
    ("POST", "/v1/fraud/markers/{marker_id}/dispute"): dict(tag=T4, summary="Dispute a shared marker that hit your customer", auth=True,
        example={"note": "This account belongs to our verified customer; the other firm's record is wrong."}, description="""
**What it does:** flags a shared marker as wrong. A disputed marker **stops counting at once** while the contributor looks at it. **Who:** reviewer, mlro, admin of a group member. `marker_id` comes from the `markers` list in an assessment result. `note` explains why (5 to 1000 characters).""" ),
    ("POST", "/v1/fraud/markers/{marker_id}/resolve"): dict(tag=T4, summary="Resolve a dispute (contributor only)", auth=True, example={"uphold": False}, description="""
**What it does:** the organisation that contributed the marker decides: `uphold: true` keeps it, `false` withdraws it. **Who:** mlro or admin of the **contributing** organisation only; others get `404`."""),

    ("GET", "/v1/companies/{country}/{company_no}"): dict(tag=T5, summary="Look up a company in an open register (NO or FI)", auth=True, description="""
**What it does:** fetches the company from Norway's Brønnøysund register (Brreg) or Finland's PRH and returns name, company form, address, registration date, **age in days**, industry code and status flags (bankrupt, winding-up). Company age feeds the fraud "young company" signal.
**Who:** analyst, reviewer, mlro, admin. **Country:** `NO` (9 digits) or `FI` (like `0112038-9`). Sweden is not available yet.
```bash
curl -s %s/v1/companies/NO/923609016 -H 'X-API-Key: playground-analyst'
curl -s %s/v1/companies/FI/0112038-9 -H 'X-API-Key: playground-analyst'
```
**Errors:** `422` invalid number or unsupported country, `502` the register did not answer. Data licences: NLOD 2.0 (Norway) and CC BY 4.0 (Finland), shown in `attribution`.""" % (BASE, BASE)),

    ("GET", "/v1/sources"): dict(tag=T6, summary="Which lists are loaded and how fresh are they?", auth=True, description="""
**What it does:** shows each required list (UN, EU, OFAC ...): its status (`OK`, `DATA_STALE`, `SOURCE_UNAVAILABLE`), version and how old the last successful fetch is. If any is not `OK`, screenings return `SCREENING_INCOMPLETE`. **Who:** any role.
```bash
curl -s %s/v1/sources -H 'X-API-Key: playground-analyst'
```""" % BASE),
    ("GET", "/v1/policy"): dict(tag=T6, summary="Your organisation's screening policy", auth=True, description="""
**What it does:** shows the thresholds and rules your organisation runs under: required lists, how old a list may be, when a match needs review, and whether a verified contradicting fact may close an alert automatically. **Who:** any role."""),
    ("GET", "/v1/audit"): dict(tag=T6, summary="Read the tamper-evident audit trail", auth=True, description="""
**What it does:** returns the latest audit events (who did what, when). Each event contains the hash of the previous one, so any edit breaks the chain. `?limit=` sets how many (default 100). **Who:** auditor, mlro, admin.
```bash
curl -s '%s/v1/audit?limit=20' -H 'X-API-Key: playground-auditor'
```""" % BASE),

    ("POST", "/v1/admin/snapshots"): dict(tag=T7, summary="Load a list snapshot", auth=True, description="""
**What it does:** uploads a parsed list snapshot (normally done by the daily job, not by hand). Records that disappear without a removal notice are handled safely: a small number becomes audited delistings, a large drop is **quarantined** until a person approves it. A delisting in one authority never affects the others. **Who:** admin only."""),
    ("POST", "/v1/admin/snapshots/{snap_id}/approve"): dict(tag=T7, summary="Approve a quarantined snapshot", auth=True, example={"reason": "Checked the official delisting notice dated 2026-12-01; the 12 missing records are listed there."}, description="""
**What it does:** a named person confirms that records missing from a quarantined snapshot were officially removed. Only then are they published as delisted. **Who:** admin or mlro. `reason` needs at least 15 characters and should cite the notice."""),
    ("POST", "/v1/admin/sources/{authority}/availability"): dict(tag=T7, summary="Mark a list source up or down", auth=True, example={"available": False, "note": "provider outage"}, description="""
**What it does:** tells the system a source is down (or back). While it is down and stale, screenings return `SCREENING_INCOMPLETE` instead of a false "no match". **Who:** admin only."""),
    ("POST", "/v1/admin/fraud/groups/{group_id}/members/{tenant_id}"): dict(tag=T7, summary="Add an organisation to a fraud-marker group", auth=True, description="""
**What it does:** lets the organisation share and receive fraud markers inside the closed group `group_id`. Group membership needs a legal basis and written rules before real use. **Who:** admin only."""),
}


_CK = "-H 'X-API-Key: playground-analyst'"
_SIM = "**Simulation:** nothing is ever sent to any authority; the receipt is labelled mock."
for _m, _p, _sum, _desc in [
    ("POST", "/v1/cases/{cid}/report", "Draft a report from a case",
     "**What it does:** drafts a suspicious-activity report from a case that has a confirmed or escalated candidate. The narrative is assembled from the case record only, the filing clock starts, and the report is saved as a DRAFT. Body (optional): `destination`, `FIU-SE-FILE-MOCK` (file upload) or `FIU-DIRECT-API-MOCK`. **Who:** analyst, reviewer, mlro. " + _SIM),
    ("GET", "/v1/reports", "List reports and their filing clocks",
     "**What it does:** lists reports with status, version and clock (`OPEN`, `OVERDUE`, `FILED_ON_TIME`, `FILED_LATE`). Filter with `?status=DRAFT|APPROVED|SUBMITTED_MOCK`. **Who:** any role."),
    ("GET", "/v1/reports/export", "Export a period's reports as evidence packs",
     "**What it does:** returns every report created between `?since=YYYY-MM-DD` and `?until=YYYY-MM-DD`, each as an evidence pack with its audit events and the audit-chain check. **Who:** any role; made for the auditor."),
    ("GET", "/v1/reports/{rid}", "Read one report with its checks, receipt and status",
     "**What it does:** returns the report, the pre-submission checks (what to fix), the filing clock, the mock receipt and the simulated status tracking. **Who:** any role."),
    ("PATCH", "/v1/reports/{rid}", "Edit a draft (narrative, grounds, destination)",
     "**What it does:** changes a draft. Approved and submitted reports are frozen; refile to change them. **Who:** analyst, reviewer, mlro."),
    ("POST", "/v1/reports/{rid}/approve", "Approve a report (second person)",
     "**What it does:** approves a draft once every check passes. The person who drafted it cannot approve it (`409`). **Who:** reviewer or mlro."),
    ("POST", "/v1/reports/{rid}/submit", "Submit an approved report (simulated)",
     "**What it does:** records a mock submission and returns a receipt marked `mock: true, sent: false`, with a content hash. " + _SIM + " **Who:** reviewer or mlro."),
    ("POST", "/v1/reports/{rid}/refile", "Refile as continuing activity (new version)",
     "**What it does:** creates version n+1 as a new draft that points back to the submitted report. **Who:** analyst, reviewer, mlro."),
    ("GET", "/v1/reports/{rid}/pack", "Evidence pack for one report",
     "**What it does:** the report, its checks, receipt and every audit event about it, plus whether the audit hash chain is intact. **Who:** any role."),
]:
    META[(_m, _p)] = dict(tag=MF, summary=_sum, auth=True, description=_desc + f"\n```bash\ncurl -s {'-X ' + _m + ' ' if _m != 'GET' else ''}%s{_p.replace('{cid}', 'CASE_ID').replace('{rid}', 'REPORT_ID')} {_CK}\n```" % BASE)

META[("GET", "/v1/assist/report")] = dict(tag=AG, summary="Assist lean versus the reviewers' final decisions", auth=True,
    description="**What it does:** for decided items, how often the final human decision matched Assist's lean (possible match or false positive), with the disagreements to look at first. Agreement is not accuracy. **Who:** auditor, reviewer, mlro, admin.\n```bash\ncurl -s %s/v1/assist/report -H 'X-API-Key: playground-auditor'\n```" % BASE)
META[("GET", "/v1/policy-qa")] = dict(tag=AG, summary="Ask how Nexus works (quoted passages, with sources)", auth=True,
    description="**What it does:** `?q=...` returns passages quoted from Nexus's governance and design notes, or a refusal when they do not answer. Nothing is generated. Not legal advice. **Who:** any role.\n```bash\ncurl -s '%s/v1/policy-qa?q=Who+approves+a+strong+match' -H 'X-API-Key: playground-analyst'\n```" % BASE)


def install_docs(app: FastAPI) -> None:
    def custom_openapi():
        if app.openapi_schema:
            return app.openapi_schema
        schema = get_openapi(title="AML Nexus API", version=app.version, description=DESCRIPTION, routes=app.routes, tags=TAGS)
        schema.setdefault("components", {}).setdefault("securitySchemes", {})["ApiKey"] = {
            "type": "apiKey", "in": "header", "name": "X-API-Key",
            "description": "Your API key. For the public playground use playground-analyst, playground-reviewer or playground-auditor."}
        for path, ops in schema["paths"].items():
            for method, op in ops.items():
                meta = META.get((method.upper(), path))
                if not meta:
                    continue
                op["tags"], op["summary"], op["description"] = [meta["tag"]], meta["summary"], meta["description"].strip()
                params = op.get("parameters", [])
                if meta.get("auth"):
                    op["security"] = [{"ApiKey": []}]
                    params = [p for p in params if p.get("name", "").lower() != "x-api-key"]
                for p in params:
                    if p.get("name") == "idempotency-key":
                        p["description"] = "Optional. A unique string for this request; if you retry with the same value you get the same screening back."
                    if p.get("name") == "status":
                        p["description"] = "Optional filter, for example OPEN, PENDING_SECOND_REVIEW or CLOSED."
                    if p.get("name") == "limit":
                        p["description"] = "How many events to return (default 100)."
                op["parameters"] = params
                if meta.get("example") is not None and op.get("requestBody"):
                    for ct in op["requestBody"].get("content", {}).values():
                        ct["example"] = meta["example"]
        app.openapi_schema = schema
        return schema
    app.openapi = custom_openapi

TXN_EX = {"event_id": "TX-100234", "customer_ref": "C-1001", "direction": "OUT", "amount": 9400.0, "currency": "EUR",
          "booked_at": "2026-11-20T10:30:00Z", "counterparty": "SE5550000000054910000003", "counterparty_country": "SE",
          "channel": "bank_transfer", "properties": [{"name": "purpose", "type": "String", "value": "invoice"}]}
RULE_EX = {"key": "just_below_limit_v2", "title": "Several transfers just below a round limit (tighter)", "family": "structuring",
           "type": "aggregate", "score": 40, "metric": "count", "window_days": 14, "filter": {"amount_between": [9000, 9999.99]}, "threshold": 3}


def _tm(method, path, summary, description, example=None, auth=True):
    META[(method, path)] = dict(tag=TM, summary=summary, auth=auth, description=description, **({"example": example} if example else {}))


_tm("POST", "/v1/screenings/batch", "Screen up to 200 customers in one call",
    """**What it does:** screens a list of customers and returns a **reconciliation**: received, screened, replayed, rejected, failed. One bad item never stops the others and the counts always balance (`balanced: true`).
**Who:** analyst, reviewer, mlro, admin. **Header:** `Idempotency-Key` (optional): each item is keyed `<key>:<customer_ref>`, so resending the same batch returns the same screenings (`REPLAYED`).
```bash
curl -s -X POST %s/v1/screenings/batch -H 'X-API-Key: playground-analyst' -H 'content-type: application/json' -H 'Idempotency-Key: book-2026-12-12' \\
  -d '{"items":[{"customer_ref":"B-1","name":"Samir Example","dob":"1979-05-12","nationality":"SY"},{"customer_ref":"B-2","name":"Anna Lindqvist"}]}'
```
**Read the answer:** `reconciliation` and `balanced` first, then `outcomes` (how many per outcome), then each `items[]` row with its `screening_id`, `outcome` and `case_id`. Every result records `engine_version` and `policy_version`.""" % BASE,
    example={"items": [{"customer_ref": "B-1", "name": "Samir Example", "dob": "1979-05-12", "nationality": "SY"}, {"customer_ref": "B-2", "name": "Anna Lindqvist"}]})
META[("POST", "/v1/screenings/batch")]["tag"] = T2
_tm("POST", "/v1/tm/transactions", "Send one transaction (idempotent)",
    """**What it does:** records one transaction for a customer. Sending the same `event_id` with the same content again returns `DUPLICATE`; the same id with different content is a `CONFLICT` (use a correction or reversal). Originals are never edited.
**Who:** analyst, reviewer, mlro, admin. **Body:** `event_id`, `customer_ref`, `direction` (`IN` or `OUT`), `amount`, `currency` (amounts are compared in EUR; other currencies are stored and reported as excluded), `booked_at` (ISO time), optional `counterparty` (kept only as a keyed hash plus a masked form), `counterparty_country`, `channel`, `tx_type`, and typed `properties[]` (`Boolean`, `Number`, `String`, `Date`).
```bash
curl -s -X POST %s/v1/tm/transactions -H 'X-API-Key: playground-analyst' -H 'content-type: application/json' \\
  -d '{"event_id":"TX-1","customer_ref":"C-1","direction":"OUT","amount":9400,"currency":"EUR","booked_at":"2026-11-20T10:30:00Z"}'
```
**Read the answer:** `status` (`ACCEPTED`, `DUPLICATE`, `CONFLICT`), `revision`, `late` (true if it arrived after newer events for the same customer) and `ingestion_id`.""" % BASE, TXN_EX)
_tm("POST", "/v1/tm/transactions/batch", "Send up to 500 transactions with a reconciliation report",
    """**What it does:** the same as the single call for many events. Each event gets its own status and a rejected one never blocks the others. The `reconciliation` block (received = accepted + duplicate + conflict + rejected) tells an operator nothing was lost.
**Who:** analyst, reviewer, mlro, admin. **Body:** `{"events":[ ... up to 500 transaction objects ... ]}`.
```bash
curl -s -X POST %s/v1/tm/transactions/batch -H 'X-API-Key: playground-analyst' -H 'content-type: application/json' -d '{"events":[{"event_id":"TX-2","customer_ref":"C-1","direction":"IN","amount":20000,"currency":"EUR","booked_at":"2026-11-20T09:00:00Z"}]}'
```""" % BASE, {"events": [TXN_EX]})
_tm("POST", "/v1/tm/transactions/{event_id}/corrections", "Correct a transaction (stored as a new revision)",
    """**What it does:** replaces what the system uses for an event with corrected content. The original revision stays on record. **Body:** `reason` and the full corrected `transaction`. A correction cannot move an event to another customer.
**Who:** analyst, reviewer, mlro, admin.""", {"reason": "amount keyed wrong at source", "transaction": TXN_EX})
_tm("POST", "/v1/tm/transactions/{event_id}/reversal", "Reverse a transaction",
    "**What it does:** marks the event as reversed so rules ignore it from now on. The original and the reversal both stay on record. **Body:** `reason`. **Who:** analyst, reviewer, mlro, admin.",
    {"reason": "payment returned by the bank"})
_tm("GET", "/v1/tm/ingestions", "Ingestion reconciliation report",
    "**What it does:** shows recent ingestions with their counts and rejection reasons, plus the current stock (events, revisions, corrected, reversed, late, customers). Use it to check that what you sent is what the system holds. **Who:** any role.")
_tm("GET", "/v1/tm/rules", "List rules and their versions",
    "**What it does:** lists every rule version with its mode (`DRAFT`, `SHADOW`, `ACTIVE`, `RETIRED`), who wrote and who approved it, and its history. A starter catalogue of 12 illustrative rules is created the first time. **Who:** any role.")
_tm("POST", "/v1/tm/rules", "Write a new rule version (starts as DRAFT)",
    """**What it does:** a rule is JSON, not code. Types: `aggregate` (count, sum, max, avg or distinct_count over a rolling window, with filters), `rapid_in_out`, `dormant`, `profile_deviation`. Unknown fields are rejected. A new version never changes live behaviour until it is activated.
**Who:** analyst, reviewer, mlro, admin.""", RULE_EX)
_tm("POST", "/v1/tm/rules/backtest", "Try a rule on history before it goes live",
    """**What it does:** runs a candidate rule against the **synthetic labelled book** (`source: synthetic`) or against your own stored transactions (`source: tenant`, no labels). Add `sweep: {param, values}` to get an operating-point table (alerts versus labelled cases caught per threshold). Nothing is stored.
**Read the answer:** `candidate` (flagged, true and false positives, precision, recall), `overall_without_candidate` versus `overall_with_candidate`, `redundant` (rules that catch nothing the other does not), `operating_points`. Numbers come from our own synthetic labels: an own test, not real-world accuracy.
**Who:** analyst, reviewer, mlro, admin.""", {"rule": RULE_EX, "source": "synthetic", "sweep": {"param": "threshold", "values": [2, 3, 4, 5, 6]}})
_tm("POST", "/v1/tm/rules/{key}/versions/{version}/transition", "Move a rule version: shadow, activate, retire, roll back",
    """**What it does:** `DRAFT -> SHADOW` (evaluated and reported, never scored), `SHADOW -> ACTIVE` (needs a **different** person with reviewer, MLRO or admin role and a reason of 15+ characters; the previous active version retires), `ACTIVE -> RETIRED`, `RETIRED -> ACTIVE` (rollback; MLRO or admin). Every move is audited with who and why.
**Who:** see above.""", {"to": "SHADOW", "reason": "try on live traffic without effect"})
_tm("POST", "/v1/tm/evaluate", "Evaluate every customer with transactions",
    "**What it does:** runs all ACTIVE and SHADOW rules for every customer, stores each run for replay, and raises one case per customer whose score reaches the review band. **Who:** analyst, reviewer, mlro, admin.")
_tm("POST", "/v1/tm/customers/{ref}/evaluate", "Evaluate one customer",
    """**What it does:** scores one customer. **Read the answer:** `score` and `band` (`BELOW_ALERT`, `REVIEW`, `HIGH`), each rule's outcome (`FIRED`, `NOT_FIRED`, `NOT_EVALUATED`) with the transaction ids behind it, `completeness` (a rule that could not look is listed, and a low score is never a clearance), `narrative` (a cited summary; it never decides) and `context` (screening and Fraud Hunter status shown separately, not added to the score). **Who:** analyst, reviewer, mlro, admin.""")
_tm("GET", "/v1/tm/runs/{run_id}", "Fetch a stored evaluation", "**What it does:** returns an evaluation exactly as produced, with the rule versions used. **Who:** any role.")
_tm("POST", "/v1/tm/runs/{run_id}/replay", "Replay an evaluation on its original inputs and rule versions",
    "**What it does:** recomputes the run from the exact transaction revisions and rule versions it used, and says whether the result is identical. This is how you show a regulator why an alert was raised. **Who:** any role.")
_tm("GET", "/v1/tm/cases", "List transaction-monitoring cases", "**What it does:** one case per customer with an alert. Filter with `?status=`. **Who:** any role.")
_tm("GET", "/v1/tm/cases/{case_id}", "Open a case with its runs and narrative", "**What it does:** the case, its decisions and every run that added evidence, each with cited transactions. **Who:** any role.")
_tm("POST", "/v1/tm/cases/{case_id}/decisions", "Decide a case (four-eyes)",
    "**What it does:** `NO_SUSPICION` needs a second, different person with reviewer or MLRO role to close; `ESCALATE` hands it to the MLRO. Reason of 15+ characters, naming the transactions relied on. Nothing is reported or blocked by this system. **Who:** analyst, reviewer, mlro.",
    {"action": "ESCALATE", "reason": "T1 to T6 show repeated transfers just below 10,000 to new counterparties."})
META[("POST", "/v1/sandbox/monitor")] = dict(tag=T1, summary="Monitoring demo on a fictional book (public)", auth=False,
    example={"preset": "rapid_in_out"}, description="""**What it does:** evaluates one customer of a fictional, synthetic book with the starter rules and returns the score, each rule's outcome, a cited narrative and completeness. Nothing is stored. Presets: `structuring`, `rapid_in_out`, `mule_fan_in`, `fan_out`, `high_risk_country`, `dormant`, `profile_deviation`, `round_amounts`, `landlord`, `payroll_company`, `house_purchase`, `normal_customer`. Or send `customer_ref` (`S0001` to `S0300`). The look-alikes (landlord, payroll company, house purchase) are innocent customers that still trigger rules: that is what tuning is for. Visual version: `/monitor`.
```bash
curl -s -X POST %s/v1/sandbox/monitor -H 'content-type: application/json' -d '{"preset":"rapid_in_out"}'
```""" % BASE)
META[("GET", "/v1/sandbox/monitor/summary")] = dict(tag=T1, summary="Monitoring demo: rule catalogue and backtest on the synthetic book (public)", auth=False,
    description="**What it does:** the starter rules, how many labelled customers each typology had and how many were caught, how many innocent look-alikes were alerted, rules that add nothing, and an operating-point table. Our own labels on synthetic data: an own test, not real-world accuracy.")
