# Design notes

## The problem

Name screening fails in two directions at once:

- **Misses.** Sanctioned and politically exposed people appear on lists under transliterated names (Muhammad / Mohammed / Mohd), with patronymics, aliases, surname-first ordering and joined or split name parts. Exact matching catches a quarter of the true hits in the test set here.
- **False alerts.** Loosen the matching and common names flood the review queue. Every false alert is analyst time, onboarding delay and a customer waiting. Plain fuzzy matching on the whole name catches almost everything but raised 24 false alerts on 38 non-matches here.

The product question is not "how fuzzy should matching be" but "how do we catch variants **and** clear namesakes, and show our reasoning to the analyst, the client and the auditor".

## Decisions

| Decision | Why | Trade-off |
|---|---|---|
| Score names part by part, not as one string | Handles reordering, missing middle names and joined parts; lets each part carry its own reason | More rules to maintain than a single similarity number |
| A transliteration key (consonant skeleton + first-vowel class) alongside Jaro-Winkler | Catches Mohammed/Muhammad and Aleksandr/Alexander that edit distance scores poorly; the vowel class keeps Hassan and Hussein apart | Hand-written rules; tuned for Arabic, Cyrillic and South Asian names first. Chinese and Korean romanisation is only partly covered |
| Every score carries match codes and plain-English explanations | Analysts decide faster when they see why; clients can argue thresholds with evidence; auditors can reconstruct decisions | Larger records in the audit log |
| DOB and nationality adjust the score after name matching, and are not just extra filters | A namesake with a different DOB is the most common false positive; a matching DOB on a weaker name is a real risk | A wrong DOB in customer data can clear a true hit. That is why the conservative policy can forbid it (`dob_mismatch_can_clear: false`) |
| Thresholds and list categories are per client, versioned and logged | Risk appetite differs (bank vs. low-value wallet); a decision must be explainable against the policy in force at the time | More configurations to test |
| Cleared false positives are remembered by content fingerprint | Stops the same namesake from being raised on every re-screen, which is where much of the review workload repeats | Suppression must lapse on any data change, or it hides a real hit. Tested |
| Re-screening on list update screens the customer book against the **delta** only | Daily list updates touch a handful of entries, so screening every customer against the full list each day wastes compute and re-raises old hits | Needs reliable list versioning; removed entries are logged, not auto-closed |
| A blocking index (phonetic key + 3-letter prefix) chooses candidates | Keeps screening fast on lists with tens of thousands of entries | A name with a typo in its first three letters **and** a different phonetic key is not a candidate. The eval compares against exhaustive scoring; no loss on this set |
| Standard library only | Easy to audit, nothing to install, runs in CI in seconds | Slower than vectorised libraries on very large books |

## Not built yet (roadmap)

1. Converters for official lists (OFAC SDN, UN Security Council consolidated list, EU financial sanctions file) into the CSV schema, plus a scheduled refresh that fails loudly.
2. A larger evaluation set written by someone other than the engine's author, and a threshold sweep that shows the recall vs. review-workload curve for each policy.
3. Optional LLM-assisted triage notes for analysts: a draft summary of the evidence for and against a match, never a decision, behind the same human-review gate.
4. Adverse media and transaction monitoring are out of scope for this repo.
