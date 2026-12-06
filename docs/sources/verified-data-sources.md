# Verified's data sources and what AML Nexus can use (6 Dec 2026)

Primary source: Verified support page "Data availability and sources in the AML Portal" (support.verified.eu/guide/data-availability-and-sources-in-the-aml-portal). Older page: PEP and sanction instant-screening API (Trapets PEP edge list + EU and UN lists). Verified's AML page says data is checked against 500+ PEP and sanctions lists.

## What Verified uses (as it states)
| Need | Provider | Dataset | Region |
|---|---|---|---|
| Sanctions, company names | Dow Jones (via Pliance) | Global sanctions lists, high-risk entity registers | Global |
| PEP and relatives/associates | Dow Jones (via Pliance) | PEP and RCA database | Global |
| Special interest persons | Dow Jones (via Pliance) | SIP database | Global |
| Sanctions and high risk | Dow Jones (via Pliance) | EC consolidated list, UN SC consolidated list, Finnish Freeze List, EU High-Risk Third Countries list | Global |
| Company info | Valu8 | Bolagsverket and Skatteverket (SE), PRH (FI), Brreg (NO), business registry (DK) | Nordics |
| Financial info | Valu8 | Official tax and financial registries | SE, NO, FI, DK |
| Beneficial owners (UBO) | Valu8 | Bolagsverket (SE), PRH (FI) | SE, FI |
| UBO and ownership map | T-rank | Brreg, Norwegian Shareholder Register | NO |
| Authentication and signing | not named | Swedish and Norwegian BankID, Finnish bank eIDs, Mobile ID, Touchsign | Nordics |

## Open or easily accessible (checked 6 Dec 2026)
| Source | Access | Status for AML Nexus |
|---|---|---|
| UN consolidated list | Public | Done |
| EU consolidated list (FSF) | Public (token) | Done |
| OFAC SDN | Public domain | Done (not in Verified's list; extra) |
| EU high-risk third countries | Public; Delegated Reg (EU) 2016/1675 as amended by 2026/46 and 2026/83; 26 countries from 29 Jan 2026 per Bird & Bird | Next: small reference table and a country-risk evidence feature. Re-check EUR-Lex for later amendments before use. |
| Finnish freeze list (NBI list) | Public list from the Financial Intelligence Unit, published in the Official Gazette | Next: check whether a machine-readable form exists; otherwise small parser |
| Brreg Enhetsregisteret (NO) | Free, no key, NLOD licence (commercial reuse with attribution) | Next: company lookup adapter |
| PRH open data (FI) | Free daily API, CC BY 4.0, basic details and financial statements; private traders excluded | Next: company lookup adapter |
| Bolagsverket "värdefulla datamängder" (SE) | Free, no contract: basic company data and digital annual reports, as API or weekly files; needs free API credentials from Bolagsverket portal | Needs Prashant to create the free account (stop-gate) |
| SCB company register API (SE) | Free API, basic firmographics | Option without account? check terms |
| Riksdag members (SE PEP level 1) | Published by Riksdagen (OpenSanctions lists 544 entities, monthly) | Option: small Swedish PEP seed; check Riksdagen terms |

## Not open (do not try to get)
- Dow Jones PEP, RCA, SIP and Dow Jones sanctions: commercial.
- Beneficial ownership in Sweden and Finland: gated (legitimate interest or contract); Bolagsverket full API (board, signatories) needs agreement and fees and bans resale.
- Norwegian UBO and shareholder map via T-rank: commercial.
- BankID, eIDs: authentication, not data.
- OpenSanctions bulk data: CC BY-NC 4.0; any use inside a for-profit business needs a paid licence. Fine for a personal non-commercial demo only if Prashant accepts that; do not present as Verified-ready.

## Build order proposed
1. EU high-risk countries table plus country-risk evidence (no network risk, small).
2. Nordic company lookup (Brreg, PRH; Bolagsverket after account): the KYB side of Verified's portal.
3. Finnish freeze list if machine-readable.
4. Riksdagen PEP seed, clearly labelled partial and Sweden-only.
Everything free; adapters tested via GitHub Actions because the build sandbox cannot reach these hosts.
