# Data source and licence register

**Plain English:** where each list comes from, what we are allowed to do with it, and what is still unchecked. Checked 4 Dec 2026. Nothing in this file is legal advice; legal review is a production gate.

| Source | Adapter | Official location | Reuse terms found | Status in AML Nexus | Open questions |
|---|---|---|---|---|---|
| UN Security Council Consolidated List | `nexus/adapters/un.py` | https://main.un.org/securitycouncil/en/content/un-sc-consolidated-list (XML at scsanctions.un.org) | Published for implementation by states and firms; the UN declares no open licence (UN terms of use https://www.un.org/en/about-us/terms-of-use) | Downloaded at run time by the operator; **not redistributed, not committed** | Confirm reuse terms for a commercial SaaS with legal |
| EU Financial Sanctions Files (consolidated, XML 1.1) | `nexus/adapters/eu.py` | https://finance.ec.europa.eu/eu-and-world/sanctions-restrictive-measures/overview-sanctions-and-related-resources_en | Reuse under Commission Decision 2011/833/EU (reported by secondary sources; primary check pending). Download URL uses a public token; an account may be required | Same as above | Confirm the token/account requirement and Decision 2011/833/EU applicability from the primary page |
| OFAC SDN list (SDN.XML) | `nexus/adapters/ofac.py` | https://ofac.treasury.gov/sanctions-list-service | US Government work | Same as above | Vessels/aircraft skipped in M1 |
| UK Sanctions List | planned | https://www.gov.uk/government/publications/the-uk-sanctions-list (only UK list since 28 Jan 2026; OFSI Consolidated List closed) | Open Government Licence (to confirm on the page) | **Not built** | Parse the new UKSL format |
| OpenSanctions | not used | https://www.opensanctions.org/licensing/ | Dataset-specific; commercial use needs a licence | Not used | — |
| Dow Jones, LSEG World-Check, LexisNexis, ComplyAdvantage, Pliance, Trapets, Perfios | not built | — | Commercial contracts | Not used. Mock adapter pattern only (`MOCK-PEP`) | Need contracts and credentials (stop-gate) |
| Synthetic fixtures | `nexus/fixtures.py`, `data/`, `eval/` | this repo | Fictional, MIT | Default for demos and tests | — |

**Rules:** raw list files are never committed. Customer data is never sent to a list provider. When a commercial connector is added, record the permitted fields, retention and redistribution rights and data-transfer location here before it is switched on.
