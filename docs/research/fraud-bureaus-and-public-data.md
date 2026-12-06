# Fraud bureaus, public data and what AML Nexus can do (6 Dec 2026)

## 1. Swedish public and bureau data
| Data | Reality | Decision |
|---|---|---|
| Company basics (name, org no, form, status, address, SNI, annual reports) | Free: Bolagsverket high-value datasets (needs free API credentials), SCB free company API | Build adapter (company data is not personal data of private people) |
| Board, signatories, share capital via Bolagsverket full API | Agreement, fees, no resale | Not free; skip |
| Beneficial owners (SE, FI) | Gated (legitimate interest) | Skip |
| Personal data on private individuals (address, income, tax data via Skatteverket-based sites such as Ratsit) | Public under the principle of public access, but personal data; those sites rely on a publishing licence (utgivningsbevis); noyb has sued Skatteverket for feeding commercial data brokers | Will not scrape or compile profiles of private people. Needs legal review. |
| Credit data (payment remarks, credit commitments, misused accounts) | Held by licensed credit agencies (UC, Creditsafe, D&B, Syna); governed by the Credit Information Act; Kronofogden data reaches the public via these agencies | Not obtainable free; using it needs a licence and a lawful purpose |
| Fraud-victim block | The five credit agencies run a joint victim block | Context only |

## 2. How fraud bureaus and consortia work (sourced)
- **Experian Hunter**: screens an application at the point of application against the lender's own data, shared consortium data, device intelligence, mortality data and watchlists; link analysis to find fraud rings; whole-of-life monitoring (alerts on open accounts when new fraud intelligence arrives); open and closed user groups; 450+ organisations in 24 countries; UK National Hunter since 1993, 25M+ applications a year; consortium members report a 45% drop in fraud versus screening only their own data.
- **Cifas (UK)**: not-for-profit, reciprocal: members must contribute confirmed fraud cases to search the database. Specified anti-fraud organisation under the Serious Crime Act 2007 (legal gateway). 775+ members; 444,000+ cases in 2025; 59% identity fraud in H1 2026; over 50% of cases come from a different sector than the filer; retention up to six years; also protects innocent victims.
- **LexisNexis ThreatMetrix and Risk Intelligence Consortium**: tokenised, anonymised signals (device, email, phone, IP, account, fraud markings) pooled across customers; local, consortium and global layers.
- **Socure**: 2 billion known good and bad outcomes; every client feeds back outcomes; first-party fraud consortium.
- **India**: RBI MuleHunter.AI (mule-account detection, deployed at 26 banks as reported), DoT Financial Fraud Risk Indicator (mobile numbers classed medium, high or very high risk, banks advised to integrate from June 2025), Central Fraud Registry, I4C suspect registry, RBI fraud risk management directions.
- **Sweden/Nordics**: no Cifas-style open consortium found; IMY has examined banks sharing customer data to fight financial crime, with legal-basis limits; Nordic B2B credit fraud is a stated D&B concern.

## 3. The pattern to copy
The moat is the network, not the algorithm: (1) contribute confirmed fraud markers, (2) match on stable identifiers (phone, email, device, address, bank account, company number, director), (3) link analysis for rings, (4) monitor after onboarding, (5) outcomes feed back, (6) governance: closed groups, retention, dispute and correction, lawful basis.

## 4. Proposed module: "Fraud Hunter" in AML Nexus (all synthetic data, free)
1. Link-graph rules over a customer's own applications: shared phone, email, address, IBAN, device, director, company across applications; ring score; reason codes.
2. Consortium-style markers using the existing per-tenant HMAC blind index idea, adapted for a closed group with a shared key per group; marker types, retention, dispute flow; no raw identifiers stored.
3. Public risk signals for companies: sanctions hit, EU high-risk country, registry status, company age, recent director or address change (from open registers).
4. Whole-life monitoring: re-run when a marker or list changes (reuses existing list-change monitoring and replay).
5. Evals: synthetic rings (mule, synthetic identity, shared-address, serial director), precision/recall and review load.
Legal gate: no real personal data; consortium use in production needs a lawful basis under GDPR and Swedish law, a governance model and DPIA.
