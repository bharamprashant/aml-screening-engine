# AML Screening Engine

[![CI](https://github.com/bharamprashant/aml-screening-engine/actions/workflows/ci.yml/badge.svg)](https://github.com/bharamprashant/aml-screening-engine/actions/workflows/ci.yml)

Explainable sanctions, PEP and terrorism-financing name screening, with per-client thresholds, a four-eyes review queue, re-screening on list updates and a tamper-evident audit log.

Built as after-hours practice by a product and program manager who has owned AML/PEP screening and KYC journeys in regulated fintech. It is not connected to any employer, client or real customer data. The point is to show, in working code, the product decisions behind screening: how to catch name variants **and** clear namesakes, and how to make every decision explainable to an analyst, a client and an auditor.

## See it in 30 seconds

```bash
git clone https://github.com/bharamprashant/aml-screening-engine && cd aml-screening-engine
python -m amlscreen --state /tmp/demo screen --name "Mohd. Ali Khan" --dob 1971-03-14 --nationality PK --client lender-standard
```

```
ad-hoc: STRONG_MATCH (top score 100.0) [client lender-standard, list a918a0e399e9, policy c1989f1e008c]
  S-001  sanctions 100.0  'Muhammad Ali Khan'  ALIAS, ABBREVIATION, DOB_MATCH, NAT_MATCH
           - matched on alias 'Muhammad Ali Khan'
           - identical once the abbreviation is expanded
           - date of birth matches (+5)
           - nationality matches (+3)
  -> review case C-0001 opened
```

Same name, different person:

```bash
python -m amlscreen --state /tmp/demo screen --name "Mohammed Ali Khan" --dob 1994-07-21 --nationality GB --client lender-standard
# NO_MATCH (65): EXACT name, but DOB_MISMATCH (-25) and NAT_MISMATCH (-10)
python -m amlscreen --state /tmp/demo screen --name "Mohammed Ali Khan" --dob 1994-07-21 --nationality GB --client bank-conservative
# POTENTIAL_MATCH: this client's policy does not let DOB evidence clear a strong name match (HELD_FOR_REVIEW)
```

Python 3.10+, standard library only. Nothing to install to run it; `pip install pytest` to run the tests.

## Results on the synthetic test set

90 labelled queries (52 true matches, 38 non-matches) against a fictional 36-entry list. Full output in [eval/RESULTS.md](eval/RESULTS.md); reproduce with `python -m eval.run_eval --show-errors`.

| Approach | True hits caught | Missed | False alerts | Recall | False-alert rate |
|---|---|---|---|---|---|
| Exact name match | 13 | 39 | 7 | 25% | 18% |
| Whole-name fuzzy (Jaro-Winkler ≥ 0.85) | 50 | 2 | 24 | 96% | 63% |
| **This engine, `lender-standard` policy** | **52** | **0** | **3** | **100%** | **8%** |
| This engine, `bank-conservative` policy | 52 | 0 | 20 | 100% | 53% |
| This engine, `wallet-lowvalue` policy | 42 | 1 | 3 | 98% | 8% |

What it shows: against whole-name fuzzy matching, the engine cut false alerts from 24 to 3 without losing a true hit, mostly by scoring name parts separately and using date of birth and nationality. The conservative bank policy raises 20 alerts on purpose: it chooses to have a person look at every namesake. That is a risk-appetite decision, made in configuration and logged, not hidden in code.

### What the numbers do and don't show

- **Same author.** I wrote the queries and the engine. One normalisation bug (dotted legal forms such as "L.L.C.") was found by the eval and fixed afterwards. Treat 100% recall as "no known gaps on cases I thought of", not as a benchmark.
- **Synthetic and small.** Fictional names, a 36-entry list, 90 queries. Real lists hold tens of thousands of entries and real customer books have messier data.
- **The 3 remaining false alerts are deliberate hard cases**: a similar name with the same date of birth (Carlos Mendez vs. Carlos Mendoza, Hassan vs. Hussain Rezaie, Zhang Wei vs. Li Wei Zhang). I would want a person to look at those, so I left the labels as "not the listed person" and counted them as false alerts rather than tuning them away.

## What it does

```
customer ──► normalise ──► candidate index ──► score each name part ──► DOB / nationality ──► client policy
                                                  (match codes)                                    │
                    ┌──────────────────────────────────────────────────────────────────────────────┘
                    ▼
     NO_MATCH (onboard)   POTENTIAL_MATCH (one reviewer)   STRONG_MATCH (two different reviewers)
                                         │
                       CLEAR → remembered for this customer + this list entry,
                               re-raised automatically if either changes
                                         │
                 every step ──► hash-chained audit log (list version + policy version recorded)
```

| Capability | How |
|---|---|
| Sanctions, PEP and CTF lists in one schema | [`data/watchlist_v1.csv`](data/watchlist_v1.csv); clients choose which categories they screen |
| Transliteration, reordering, initials, abbreviations, split/joined names, titles, legal forms | [`normalize.py`](amlscreen/normalize.py), [`phonetic.py`](amlscreen/phonetic.py), [`matcher.py`](amlscreen/matcher.py) |
| A reason for every score | 20 match codes, see [docs/MATCH_CODES.md](docs/MATCH_CODES.md) |
| Per-client thresholds and risk appetite | [`config/clients.json`](config/clients.json), versioned with every decision |
| Manual review with four-eyes on strong matches | [`workflow.py`](amlscreen/workflow.py), rules in [docs/GOVERNANCE.md](docs/GOVERNANCE.md) |
| Cleared false positives stay cleared, until data changes | fingerprint-based suppression |
| Re-screening on list update, against the delta only | `python -m amlscreen rescreen --old-list ... --new-list ... --customers ...` |
| Tamper-evident audit trail | `python -m amlscreen audit verify` |

Design decisions and trade-offs: [docs/DESIGN.md](docs/DESIGN.md).

## Try the full workflow

```bash
S="python -m amlscreen --state /tmp/demo2"
$S batch --customers data/customers.csv                     # onboarding screen of 12 customers
$S cases                                                    # the review queue
$S decide C-0002 --action clear --reviewer anna --reason "Passport DOB 1994, UK national; listed person born 1971"
$S decide C-0001 --action confirm --reviewer anna  --reason "Name, DOB and nationality all match S-001"
$S decide C-0001 --action confirm --reviewer bilal --reason "Agree; identifiers match, onboarding refused"
$S rescreen --old-list data/watchlist_v1.csv --new-list data/watchlist_v2.csv --customers data/customers.csv
$S audit verify
python -m amlscreen codes                                   # every match code explained
```

## Tests

```bash
pip install pytest && python -m pytest -q      # 59 tests
```

The tests cover normalisation and matching rules, the review rules (reason required, four-eyes, no self-approval, disagreement escalates), suppression lapsing on data change, delta re-screening, audit tamper and deletion detection, and guard the headline eval numbers above.

## Not built yet

Converters and scheduled refresh for official lists (OFAC SDN, UN, EU), an independently written eval set with a threshold sweep, and optional LLM-drafted triage notes for analysts behind the same human gate. Adverse media and transaction monitoring are out of scope. Details in [docs/DESIGN.md](docs/DESIGN.md#not-built-yet-roadmap).

## Data

All names, dates and programmes in `data/` and `eval/` are invented for testing. Any resemblance to real people or companies is coincidental. Do not use this engine for real compliance decisions.

## Licence

MIT
