# AML transaction monitoring: how 28 platforms do it, and what AML Nexus should build

Research date: 12 Dec 2026. Author: Claude, for Prashant Bharam. Purpose: learn how transaction-monitoring (TM) products work, so a monitoring module can be added to AML Nexus.

## 0. How to read this, and what was and was not done

- **Read in depth (primary documentation):** Marble (docs), Tazama (the Linux Foundation project: I cloned its docs repo and read the rule, typology and lifecycle files), Didit (rule schema and preset library), Corsa (rule builder reference), Complead (rule anatomy, 25-rule library, calibration, lifecycle), Sumsub (rules overview), Oracle (compliance agent guide, table of contents and one section), Wolfsberg Group (2024 and 2025 monitoring statements, summaries).
- **Read at marketing level only (vendor product pages and press material):** Flagright, Unit21, ComplyAdvantage, Sardine, Hawk, Lucinity, Tookitaki, Salv, Trapets, Featurespace, Napier, NICE Actimize, ThetaRay, Quantexa, Feedzai, Resistant AI, Alessa, Alloy, Zyphe. What they say about results ("70% fewer false positives" and similar) are **vendor claims**, not verified.
- **"Try it out":** I did not run any product. Commercial platforms are behind sales demos. I cloned the open-source repos (Tazama docs, Jube, Marble) and read their rule models, but did not start their containers. Marble's repo is a thin wrapper here (the backend is elsewhere), so its model comes from its docs.
- Thresholds quoted below are **illustrative opening values published by vendors**, not law. The sources themselves say so. They need calibrating on real data.

## 1. The 28 platforms at a glance

| # | Platform (origin) | Type | The approach, in one line | Idea worth borrowing |
|---|---|---|---|---|
| 1 | **Marble** (France) | Open core | Scenarios with triggers, variables and scored rules; score ranges give approve / review / decline | Negative-score rules ("customer for 2+ years") lower risk; custom data model |
| 2 | **Tazama** (Linux Foundation, Gates Foundation) | Open source, Apache-2.0 | Single-purpose rule processors feed typology processors with weights; alert and interdiction thresholds | Banded sub-rules with a reason string each; rule parameters in config, not code |
| 3 | **Jube** | Open source (AGPLv3) | Hybrid: rules, velocity, supervised and unsupervised ML, case management | A rule builder that compliance staff can edit |
| 4 | **ezrules** | Open source | Python-like rule language plus labels for a feedback loop | Outcome labels feed rule analytics |
| 5 | **Flagright** | Vendor | No-code IF/THEN, shadow rules, historical backtesting, rule analytics | Shadow rule before activation; "which rules underperform" view |
| 6 | **Unit21** | Vendor | Scenario, dynamic and real-time rules; backtesting and shadow mode | Real-time rules log every evaluation, even passes |
| 7 | **Sumsub** | Vendor | Rule hub: rules grouped as use cases and bundles (Velocity, Counterparty, Amount Patterns, Geographic Risk, Device, Email...) | Each rule belongs to one bundle, can serve many use cases |
| 8 | **Didit** | Vendor | Rule JSON with scope, conditions, aggregation, actions; modes Active / Test / Disabled; backtest API | Preset library with a score each; `open_case` action with grouping |
| 9 | **Corsa** | Vendor | Rule builder: entities (transaction, client, wallet, bank account, device), 9 aggregation types | `median`, `stddev`, `percentile` as aggregations; alert priority and due date |
| 10 | **Alloy** | Vendor | Aggregations per entity or per account, and per counterparty | Minutes and hours as windows |
| 11 | **Zyphe** | Vendor | Rules live in versioned policies; backtest panel in the builder | Policy = published version of a rule set |
| 12 | **ComplyAdvantage Mesh** | Vendor | Risk-pattern rules, composable data model, natural-language rules, AI agents that triage | Rules and thresholds configured per customer risk level |
| 13 | **Sardine** | Vendor | Rules plus device and behaviour signals; scoring against each customer's own baseline and cohort | Profile-consistent activity stays out of the queue |
| 14 | **Hawk** (Germany) | Vendor | Rules plus unsupervised anomaly detection; "white-box" reasons for every alert | Explainable overlay, customer risk rating next to monitoring |
| 15 | **Lucinity** (Iceland) | Vendor | Scenario builder, AI copilot, customer 360, SAR drafting | Case work and narrative as the centre of the product |
| 16 | **Tookitaki** (Singapore) | Vendor | Community typology library as shareable "insight cards"; automated threshold tuning | Typology as a reusable, validated object |
| 17 | **Salv** (Estonia) | Vendor | Bridge: bank-to-bank information requests under supervisor oversight; anonymised collaborative scenario library | Shared scenarios without shared customer data |
| 18 | **Trapets** (Sweden) | Vendor | Nordic TM, KYC, screening and market surveillance; Swedish data centres | The closest local competitor and reference point |
| 19 | **Featurespace ARIC** (UK, now Visa) | Vendor | Profiles "good" behaviour; adaptive rules and models | Adaptive thresholds that move with the customer |
| 20 | **Napier AI** (UK) | Vendor | Tuning to a risk-based appetite, no-code rules, segmentation | Judge effectiveness by risk caught, not alert count |
| 21 | **NICE Actimize SAM** | Vendor | Entity-centric; segmentation and tuning; above-the-line and below-the-line testing | Sample alerts just *below* the threshold to check what is missed |
| 22 | **Oracle Compliance Agent** | Vendor | Threshold sets per segment; an adversarial "agent" tries to move money past the scenarios; scenarios ranked Gold / Silver / Bronze | Test your own rules by attacking them |
| 23 | **ThetaRay** (Israel) | Vendor | Unsupervised ensemble that flags structure anomalies "no rule was written for" | Anomaly overlay catches what rules cannot |
| 24 | **Quantexa** (UK) | Vendor | Entity resolution plus graph; "contextual monitoring" of relationships, not single transactions | Resolve who is who first, then monitor |
| 25 | **Feedzai** (Portugal / US) | Vendor | Fraud and AML on one data model; 100+ scenarios; whitebox explanations | One profile for fraud and AML |
| 26 | **Resistant AI** (Czechia) | Vendor | AI add-on between an existing TM and case management; ensembles of simple models | Re-rank existing alerts rather than replace the system |
| 27 | **Alessa** (Canada) | Vendor | Rules plus analytics; cases for single alerts or groups; bring your own models | Alerts grouped into a case |
| 28 | **Complead / Sanction Scanner** | Vendor guide | Five parts of a rule; 25-rule library in 7 families; calibration and lifecycle | The most usable written rule catalogue (section 3) |

Seen in comparison articles but not researched: Strise, Bureau, Chainalysis, Elliptic, TRM, SAS, Fenergo.

## 2. What nearly every platform does the same way (the convergent patterns)

1. **A rule has five parts:** trigger, threshold, window, scope, action (Complead). Didit and Corsa implement exactly this as JSON.
2. **Aggregations over a time window are the core primitive:** count, sum, max, min, average, distinct count (Didit); also median, standard deviation, percentile (Corsa); windows from minutes to years; filters; per account and per counterparty (Alloy). Didit notes filters are equality or membership only, so ranges go on the metric (for example "20+ transfers in 30 days where the largest is under 10,000").
3. **Rules add score; bands decide.** Marble's real-time example: 0 to 20 approve, 20 to 80 review, above 80 decline; some rules carry negative scores. Didit: review threshold 75, with each preset worth +20 to +100.
4. **A typology layer sits above rules.** Tazama: rules are boolean or banded; a typology config says how much each sub-rule outcome contributes, plus an alert threshold and a separate interdiction (block) threshold. Sumsub: "use cases" over "bundles".
5. **Rules change safely:** draft, backtest on history, shadow or "Test" mode on live traffic with no effect, then active. Every rule versioned, one-click rollback, who changed what and why, and the decision to ship belongs to a named owner (Complead, Didit, Flagright, Unit21, Zyphe, Tazama).
6. **Calibrate per segment, from data.** Baseline by segment (mean and standard deviations, percentiles, peers, the customer's own history), then choose the threshold by backtest. Complead's worked example: SME cash deposits, 12 months, 18 past cases; a line at about 34,000 caught all 18 with 200 alerts a month, a line at 55,000 caught 11. That table (alerts versus cases caught per threshold) is the key artefact.
7. **Measure the rules themselves:** alert volume, true positives, clearance rate, redundant rules (retire a rule when another catches everything it catches). Tazama: telemetry, detection rate, false-positive rate. Oracle ranks scenarios Gold / Silver / Bronze by resistance to an adversary.
8. **One case per customer:** alerts are grouped; each alert is closed with a written reason or escalated (Complead, Didit `open_case`, Alessa).
9. **Every alert says why.** Tazama attaches a reason string to each sub-rule; Hawk and Feedzai sell "white-box" reasons. Regulators and the Wolfsberg Group (2024, 2025) stress that senior staff, investigators and regulators must be able to understand and challenge outcomes.
10. **Context beyond the transaction:** device, identity, network, entity resolution (Sardine, Quantexa, Feedzai, Sumsub). Quantexa's pitch: monitor relationships, not transactions in isolation.
11. **Hybrid, with AI as an overlay:** rules for known typologies; anomaly models for the unknown (ThetaRay, Hawk, Featurespace); AI to triage, summarise and draft narratives (Lucinity, Flagright, ComplyAdvantage).
12. **Shared knowledge without shared data:** Tookitaki's typology cards, Salv's anonymised scenario library and Bridge.
13. **Effectiveness over volume:** the Wolfsberg Group (July 2024 and Aug 2025) says rising report volumes are not producing proportionate outcomes and pushes outcome-based measures such as precision and recall.

## 3. A starter rule catalogue, from published libraries

Opening values taken from Complead and Didit. **Calibrate before use; only a few US lines are statutory, none applies to Sweden.**

| Family | Rule | Published opening parameters |
|---|---|---|
| Structuring | Many just-under-threshold transfers | 20+ transfers under 10,000 in 30 days (Didit, +35); 3+ deposits in 5 days, total above a line (Complead) |
| Structuring | One transaction just below a line | 9,000 to 9,999 (Didit, +25) |
| Structuring | Round amounts | 10k, 25k, 50k, 100k and so on (Didit, +20); 5+ exact 1,000 multiples in 30 days (Complead) |
| Velocity | Burst versus own history | Inbound 10+ and 5x the 90-day daily average (Complead) |
| Velocity | Volume spikes | Outbound at least 100,000 in 30 days; at least 50,000 in 7 days; 30,000 in any 4 hours (Didit) |
| Layering | Rapid in and out | Outbound within 6 hours of inbound (Didit, +60); 80% out within 48 hours (Complead) |
| Mules | Fan-in | One counterparty receives from 5+ distinct senders in 7 days (Didit); 8+ senders in 7 days (Complead) |
| Mules | Fan-out | 10+ new beneficiaries in 24 hours (Complead); 6+ distinct counterparties in 24 hours (Didit) |
| Geography | High-risk country | Counterparty country on a high-risk list (Didit, +40); 4+ countries in 24 hours (Didit) |
| Behaviour | Dormant account wakes up | 180 days dormant then 10x volume (Complead); first transaction after 365 days (Didit) |
| Behaviour | New account, high turnover | Under 30 days old, 8+ sources, 80% out in 24 hours (Complead) |
| Network | Path to a screening hit | 3 hops to a screening hit (Complead) |

Rule shape worth copying (Tazama): a "banded" rule returns one of several sub-rules, each with a reason ("two similar amounts in recent history"), and there are explicit exit conditions ("insufficient history") so the rule never guesses.

## 4. Where AML Nexus stands

**Already stronger than or equal to most:** explainable reason codes; hash-chained audit trail; replay of any decision on the original data and policy; four-eyes decisions; scoped suppressions that expire on change; per-tenant keyed hashes of identifiers; Assist summaries that cite evidence and abstain when evidence is thin; fraud-link analysis; never a false "clear".

**Missing for monitoring:** transaction data; rule aggregations; versioned rules and typologies; backtest and shadow mode; alert-to-case grouping; segment baselines; rule performance metrics.

**Two Nexus rules to keep:** the system never decides (it refers); and incomplete data is stated as incomplete (as with `SCREENING_INCOMPLETE`, a monitoring run on partial data must say so).

## 5. Proposed module: Nexus Monitor

### Design
- **Ingest:** `POST /v1/transactions` (idempotent, tenant-scoped). Counterparty accounts stored as keyed hashes plus a masked form, as identifiers are today. Fields: customer_ref, direction, amount, currency, counterparty hash, counterparty country, channel, type, timestamp.
- **Rule format (JSON):** scope; conditions (field, operator, value); optional aggregation (metric, window, equality filters, threshold); bands with a reason each; score; exit conditions for "insufficient history". Modes: draft, test (shadow), active, disabled. Immutable versions.
- **Typologies:** a named set of rules with weights, an alert threshold and a review band. Alerts always cite which rules fired, with the transaction ids behind each.
- **Governance:** activating a rule or changing a threshold needs a second person (reuse the four-eyes machinery). Every evaluation is audited and replayable on the rule version that ran.
- **Alerts to cases:** one case per customer per period, using the existing case and decision flow, plus Assist narratives that cite transaction ids (T1, T2...) the way it cites E1, E2 today.
- **Context links:** a sanctions-hit customer or a Fraud Hunter ring member raises the score (the Quantexa and Sardine idea, using our own modules).
- **Evaluation:** a synthetic generator injects each typology into benign traffic; a table of alerts versus cases caught per threshold (the Complead table); a rule-performance page (alerts, escalation rate, redundant rules). Own synthetic data, same author: say so.
- **Evasion test (from Oracle):** automatically generate "just below the line" patterns and show which rules still catch them.

### Phases
1. **Engine:** transaction model, 12 starter rules from section 3, aggregation windows, scoring, bands, reasons, API, tests, synthetic generator.
2. **Safe change:** versions, shadow mode, backtest with the operating-point table, four-eyes activation, replay.
3. **Analyst experience:** alerts into cases, Assist narrative, a demo page with ready scenarios.
4. **Calibration:** segment baselines (peer and own history), rule performance metrics, evasion tests.

### Not to build, and not to claim
- No machine-learning anomaly model yet (needs real data; say it is the next layer, as ThetaRay and Hawk do).
- No claim of regulatory approval or of a false-positive rate on real data. Say "on synthetic data we generated".
- No threshold presented as legal. State which values are opening values.
- Real customer transactions remain a stop-gate (privacy and licensing).

## 6. Interview framing (first draft; see section 9 for the refined version)

"I studied 28 monitoring platforms. They converge on five things: scored rules over time windows, a typology layer, safe change with backtest and shadow, segment-based calibration, and explainable alerts grouped into cases. Nexus already had the explainability, audit and four-eyes parts; I added the monitoring engine and the change-safety loop, and I measure it with a generated test set rather than claims."

## 7. Second research source: ChatGPT benchmark (PDF, 12 Dec 2026)

Prashant supplied a second desk-research report ("AML Nexus Global Transaction Monitoring Benchmark", 18 pages, 20 providers plus Verified/Pliance). Its method is stricter than mine: every provider carries an **evidence tier** (A endpoint reference, B technical guide, C product disclosure), and it states what was *not* established. Only five of its providers are new to this document (SEON, iDenfy, SAS, SymphonyAI, Fenergo), so the combined set is about 33 platforms. I did not independently re-check its endpoint details; I verified only the AMLA dates (section 9) and could not open the Pliance docs (robots.txt blocked the fetch), so the Pliance contract below is **as reported by that PDF**.

### 7.1 Published API contracts (as reported; confirm on the live references before copying)

| Provider | Observed interface | Design lesson |
|---|---|---|
| Pliance (Verified) | X-API-KEY; POST /v1/api/customers/{id}; POST /v1/api/customers/{customerId}/transactions/{id}; amount and booking date required; optional counterparty reference; typed properties (Boolean, Number, String, Date, NumberRange, DateRange) | Transactions hang off a known customer; types are declared, not guessed |
| Flagright | POST /transactions (transactionId, type, timestamp, transactionState, originUserId, destinationUserId); response lists rule hits and actions; GET /management/rules | Lifecycle state on the event; verification differs from final settlement |
| Sumsub | POST .../applicants/{id}/kyt/txns/-/data; async scoring endpoint for unregistered applicants; HMAC-SHA256 signed | Event types decide required fields; applicant-centric |
| ComplyAdvantage Mesh | POST /v3/transactions/process with a configurations array (processing type, sync or async); returns hold or process | One call dispatches to separate modules; keep their results separate |
| Lucinity | POST /api/actors; POST /api/v2/transactions; riskAssessments per actor | Monitored entity is not the counterparty; risk assessment is not raw evidence; observation is not case |
| Fenergo | OAuth 2.0; sender, receiver, value; entities by external id or inline; separate batch and observability resources; typed tenant custom fields | Batch traceability; wrong field types fail validation; keep original events and corrections |
| Oracle FCCM | Object-store load, staging, pipeline, batch run, case generation | Ingestion completeness, reconciliation and lineage are product features |
| SEON | Fraud API (signals, matched rules, score) separate from AML API | A fraud score is not an AML suspicion |
| Salv | REST transaction submit; real-time result returned to the payment system, which executes any hold | The system recommends; the institution executes |

### 7.2 New ideas this adds beyond sections 2 to 5

1. **Four distinct jobs:** customer screening, payment screening, fraud controls and AML transaction monitoring can share data but not decision meaning. Keep their results and states separate (Nexus already does this for screening versus Fraud Hunter).
2. **Real-time versus retrospective:** pre-payment checks return fast; behavioural analysis runs later (Lucinity, Mesh, Oracle). Nexus Monitor should start retrospective and batch; do not promise payment-blocking latency.
3. **Event integrity as a first-class requirement:** idempotent ingestion identifier; duplicate, late, corrected and reversed events handled explicitly; original events preserved even when a correction changes the current view (Fenergo, Oracle, Mesh).
4. **Typed custom attributes** per tenant, validated, so segments can add data without changing the core contract (Pliance, Fenergo, Lucinity).
5. **Scenario catalogue as maintained content:** each scenario records purpose, data requirements, applicability, owner, validation history and limitations (Tookitaki).
6. **Governed configuration, not arbitrary code:** permission-controlled rule authoring; iDenfy's SQL rules are cited as a risk to avoid, a JSON rule format as in section 5 is safer.
7. **Overlay positioning:** Hawk, ThetaRay and SymphonyAI sell an AI layer over a client's existing engine. For Verified, a case-intelligence or Assist layer may be lower-friction than a full engine.
8. **Separate risk streams:** fraud, sanctions and AML observations stay independently interpretable; never auto-clear unrelated alerts (Sardine, Lucinity, SEON).
9. **Segment-level performance:** track quality per segment, not only overall (SAS).
10. **Reconciliation and observability** for ingestion jobs: counts received, accepted, rejected, failed, with an operator view.

### 7.3 Evaluation dimensions to adopt (PDF page 17)

Data quality (completeness, duplicates, corrections, freshness); detection quality (precision and recall on adjudicated cases, with sample limits, per typology and segment); operational quality (alerts per customer, backlog, time to disposition; alert-to-case conversion is a proxy, not proof of laundering); rule governance (approval, version, effective date, simulation results, rollback rationale); AI quality (evidence support, omissions, reviewer edits, unsupported statements, abstention, latency, cost); service reliability (no silent clear on a failed required check); commercial value (integration effort, minutes saved per review, cost per case).

### 7.4 Priorities proposed by that report (author-assigned, not verified gaps)

P0: transaction context (entity distinct from account, counterparty, transaction); event integrity; rule lifecycle (versions, approval, replay, non-enforcing tests); review traceability. P1: separate risk streams; batch operations; governed configurability. P2: AI value validation.

## 8. Revised Nexus Monitor build plan (merges both sources)

Changes to section 5:

- **Phase 1 additions:** `ingestion_id` on every event; idempotent POST keyed by tenant and event id; explicit event status (received, accepted, rejected, corrected, reversed); original events immutable, corrections stored as new linked records; typed tenant custom properties with validation; separate tables for customer (monitored entity), account, counterparty, transaction; retrospective and batch evaluation only (no payment-blocking promise); ingestion report with counts and rejection reasons.
- **Phase 2 additions:** scenario catalogue entries with purpose, data needs, applicability, owner, validation history, limitations; non-enforcing mode; replay of an alert on the scenario version that raised it.
- **Phase 3 additions:** observations stay separate from cases; Fraud Hunter and sanctions signals appear as labelled context, never merged into one score or used to auto-clear; Assist narrative abstains when data is incomplete.
- **Phase 4 additions:** performance by segment; precision and recall on the synthetic labelled set with explicit limits; alerts per monitored customer and time to disposition once cases exist.
- **First demo scenario:** rapid movement of funds, plus a profile-deviation example (activity far from the customer's expected profile) for the CPO conversation.
- **Wording rule:** every metric is labelled "synthetic data, own tests".

## 9. Interview framing (refined) and regulatory context

**Regulatory context.** AMLA published two sets of guidelines on 2 December 2026, one on business-wide risk assessment and one on ongoing monitoring; they apply from 1 January 2028, firms should prepare policy and procedure changes from 10 July 2027 when the AML Regulation applies, and complete business-wide risk assessments by 31 December 2028 (AMLA press release, retrieved by me). The PDF also cites Article 26 of Regulation (EU) 2024/1624 on ongoing monitoring; I did not re-read that article. Product reading: this is a readiness opportunity, not a claim that every customer needs a bank-scale engine.

**How to say it to Luisa (from both reports, kept honest):** "I benchmarked about 30 providers and looked at Pliance's public documentation. What stood out is the separation between ingesting activity, real-time controls, retrospective detection and investigation. Flagright's rule lifecycle, Lucinity's actor model and Mesh's orchestration solve different parts of the same problem. I would first learn which Verified segments need transaction-level monitoring, what activity data they hold, and where the friction is, then prioritise measurable outcomes rather than copy a competitor. I built a small prototype on synthetic data to learn the mechanics: scored rules, backtest, shadow mode and cited case narratives."

**Questions to ask her:** how Pliance TM fits current product strategy; which segments need transaction monitoring rather than ongoing due diligence; whether the biggest burden is data integration, alert quality, case documentation or configuration; which AI-assisted workflow has the clearest customer value and what quality gates apply.

**Do not overstate:** an alert is not proof of crime; a low score is not a clearance; a self-retrieval test is not real-world accuracy; an audit log is not regulatory compliance; no production scenario tuning experience.

## 9a. Why this matters for the Verified interview (from the ChatGPT interview-prep chat, 12 Dec 2026)

The shared ChatGPT chat is interview preparation for Verified (CPO Luisa Stock, who worked 12 years at Klarna in financial crime and KYC), not monitoring research. Its relevant points:

- It rates "AML transaction-monitoring scenarios" as only **Partial** in the fit to the job description. Nexus Monitor is the direct way to turn that into hands-on evidence.
- Its suggested answer to "Do you have hands-on transaction-monitoring experience?" describes designing a rapid-movement-of-funds scenario: risk first, data needs, risk-based conditions, investigation workflow, validation on history, rule governance before rollout. That is the same lifecycle the platforms use (sections 2 and 5), so Monitor should demonstrate exactly those steps.
- It warns: do not imply production scenario tuning or regulatory-reporting experience; describe the 200/200 sanctions test as a self-retrieval test on sampled names; separate working prototypes from enterprise production AI.
- Consequence for wording: say "built a monitoring prototype on synthetic data, with backtest and shadow mode", never "tuned production scenarios".
- The first scenario to build and demo should therefore be **rapid movement of funds** (in and out within hours), with the backtest table and a cited Assist narrative.

## 10. Sources

- Marble documentation: https://docs.checkmarble.com/docs/the-typical-marble-implementation
- Tazama documentation (cloned): https://github.com/tazama-lf/docs (Product/complete-example-of-a-rule-processor-configuration.md, complete-example-of-a-typology-processor-configuration.md, Creating-and-Maintaining-Processors/Tazama-Rules-Life-Cycle.md)
- Didit rules and library: https://docs.didit.me/transaction-monitoring/rules.md and /rules-library
- Corsa conditions reference: https://docs.corsa.finance/transaction-monitoring/conditions-reference.md
- Complead (Sanction Scanner) rule guide: https://complead.ai/blog/transaction-monitoring-rules
- Sumsub rules overview: https://docs.sumsub.com/docs/about-rules
- Flagright: https://www.flagright.com/post/intelligent-rule-management-for-financial-crime-compliance-teams
- Unit21: https://docs.unit21.ai/docs/real-time-rules and https://www.unit21.ai/solutions/aml-monitoring
- Alloy: https://uk.alloy.com/product-updates/more-flexible-aggregations-now-available-for-transaction-monitoring-rules
- Oracle Compliance Agent guide: https://docs.oracle.com/en/industries/financial-services/ofs-analytical-applications/compliance-agent-cloud/24.11.01/ofsug/segment-performance1.html
- NICE Actimize: https://www.niceactimize.com/Lists/Brochures/segmentation_and_tuning_datasheet.pdf
- Tookitaki: https://www.tookitaki.com/afc-ecosystem
- Salv: https://salv.com/news/collaborative-scenario-library-transaction-monitoring/ and https://salv.com/blog/salv-bridge-estonia-pilot-outcomes/
- Hawk: https://hawk.ai/our-products/transaction-monitoring
- Lucinity: https://lucinity.com/transaction-monitoring
- ThetaRay: https://thetaray.com/cross-border-payment-monitoring/
- Quantexa: https://quantexa.com/solutions/aml/
- Feedzai: https://feedzai.com/?p=124455
- Resistant AI: https://resistant.ai/products/transactions/
- Sardine: https://www.sardine.ai/transaction-monitoring
- ComplyAdvantage: https://complyadvantage.com/mesh/transaction-monitoring-software/
- Featurespace: https://www.featurespace.com/?p=1543
- Napier: https://www.napier.ai/post/future-ai-transaction-monitoring-aml
- Trapets: https://europeanpurpose.com/tool/trapets
- Wolfsberg Group, Effective Monitoring for Suspicious Activity (2024, 2025): https://wolfsberg-group.org/news/69
- EY Nordic AML transaction monitoring survey: https://www.ey.com/en_no/insights/financial-services/nordic-aml-transaction-monitoring-survey
- Finansinspektionen, FFFS 2017:11: https://www.fi.se/contentassets/423320243f35401f97aa85d5562df59c/fs1711.pdf


Additional sources for sections 7 to 9: the ChatGPT report's own primary-source lists (Pliance https://docs.pliance.io/tms-api-overview/, Flagright, Sumsub, Mesh, Lucinity, Fenergo, SEON, Oracle, SAS, SymphonyAI, iDenfy, Salv pages as listed in that PDF); AMLA press release https://www.amla.europa.eu/press-release-amla-publishes-guidelines-assessing-and-monitoring-money-laundering-risks_en ; Regulation (EU) 2024/1624 https://eur-lex.europa.eu/eli/reg/2024/1624/oj/eng (cited by the PDF, not re-read).
