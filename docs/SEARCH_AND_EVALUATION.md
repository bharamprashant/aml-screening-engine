# Search, security and evaluation: how AML Nexus finds names

Audience: Prashant (to explain it), reviewers, future maintainers. Plain language first, detail second.

## 1. The problem in one paragraph
A sanctions list says "Muammar Gaddafi". Your customer is typed as "Moammar Khadafy". A string comparison says "different". A regulator says "you should have caught that". The opposite failure is just as costly: if the system alerts on every "Mohammed Ali", analysts stop trusting it. Search quality is therefore two numbers, never one: **recall** (did we find the true match) and **false-positive rate** (how many wrong alerts did we raise).

## 2. The pipeline (what happens on one search)

1. **Normalise** (`amlscreen/normalize.py`). Lowercase, strip accents and punctuation, transliterate non-Latin scripts to Latin (`anyascii`, plus our own Arabic-script romaniser and a CJK syllable splitter), drop titles and honorifics (Dr, Sheikh, Mr), strip legal forms for organisations (LLC, GmbH, AB), expand abbreviations (Lab/Laboratory). Why: most "different spellings" disappear once both sides are folded the same way.
2. **Candidate generation** (`nexus/screening.py`, class `_Index`). We cannot score a name against 25,000 records on every request. The index stores several cheap keys per name: transliteration skeleton, 3-letter prefix, loose consonant key, coarse sound key, token to entity map, and a half-word map for typos. A query asks the index for records sharing keys; they are ranked by number of key hits and capped at 2,000 candidates and 12 query tokens (hard cap, so hostile input cannot make a request expensive). Measured at 25k records: median 1 ms, p95 4 ms, max 66 ms.
3. **Scoring** (`amlscreen/matcher.py`). Each query token is aligned to the record token it resembles most. Similarity tiers, strongest first:
   - exact; initial ("J." for "John")
   - known given-name equivalents (Mohammed/Muhammad, Alexander/Aleksandr/Sasha, Jose/Joseph...) 0.90
   - same transliteration key 0.90
   - particle join ("Al Rashid" vs "Alrashid", "Van der Berg" vs "Vanderberg") 0.92
   - same consonants, different vowels (Arabic/Persian/Hebrew style) 0.88
   - same coarse sound key (Gaddafi/Khadafy/Qadhafi) 0.86
   - edit distance 1 (names of 5+ letters) or 2 (9+ letters), Damerau-Levenshtein so a swapped pair of letters counts as one
   - Jaro-Winkler with floors (0.88; 0.93 for short names)
   - a length-ratio guard (shorter/longer at least 0.72) stops "Tran" matching "Tranhoa".
   Then penalties: extra tokens in the record (less for an organisation's short form), missing tokens, reordering handled separately (Wang Yi / Yi Wang).
4. **Evidence** (`nexus/evidence.py`). A name score is not an alert on its own. Date of birth, nationality and identifiers are compared as evidence: agree, partial, contradict, or unknown. A swapped day/month is only a partial match, not a contradiction (typing 03/04 for 04/03 is common).
5. **Decision states and review.** STRONG / POSSIBLE / none against tenant-configurable thresholds (retrieval 75, strong 90). Strong hits need two different reviewers (maker-checker). Every decision is hash-chained in the audit log.

Principle: **every score has a code** (`docs/MATCH_CODES.md`: NAME_EQUIVALENT, UNVOWELLED_MATCH, DOB_FORMAT_SWAP...). An analyst or regulator can see why a pair matched. No black box.

## 3. Languages and scripts
- Latin with diacritics: folded (Sjöberg = Sjoberg = Sjoeberg).
- Cyrillic, Greek, CJK, Devanagari, Hangul: `anyascii`; Chinese names split into syllables (XiJinPing becomes xi jin ping).
- Arabic/Persian/Hebrew script: own romaniser (consonant skeleton, article "al-" stripping, Abd/Abdul handling, apostrophes joined: Qa'ida = Qaida).
- Entity names in the list's own script are searchable in that script and in Latin.
Not solved (documented honestly): cross-language translations of organisation names (National Bank of Iran vs its Persian name), nicknames as aliases (El Chapo) unless the list carries them, Wade-Giles and dialect surname variants (Tan/Chen), Japanese kanji read as Chinese, German J/tsch spellings of Slavic names.

## 4. Security of search, indexing and hashing
| Concern | Control |
|---|---|
| Identifier lookups (passport, national ID) must not expose raw values | Stored and compared as **HMAC-SHA256 blind indexes**, one key per tenant derived from `NEXUS_MASTER_KEY`. Equal values match; the database never holds a usable ID. A leaked database alone reveals nothing. |
| Same ID in two tenants must not link | The per-tenant key makes the same value hash differently per tenant. |
| Tampering with decisions | Hash-chained audit: each entry includes the previous entry's hash; verification endpoint detects any edit or deletion. |
| Query privacy on the public "Try it" | Stores nothing, logs no queries, rate limited to 10 per minute. A test asserts it. |
| Denial of service by crafted input | Token cap 12, candidate cap 2,000, input length limits, fuzz tests with hostile strings (very long, unicode control characters, injection strings). |
| Injection | SQLAlchemy parameterised queries only; no string-built SQL; XML parsed with `defusedxml`. |
| Web | Strict CSP and security headers; CodeQL on every push. |
| Secrets | Only in Render/GitHub secret stores, never in the repo. |
Note on hashing: HMAC is used for **exact identifiers** only. Names cannot be hashed for fuzzy search because hashing destroys similarity; names on public sanctions lists are public data. Customer names are screened in memory and the sandbox keeps nothing. For real customer data a design review comes first (stop-gate).

## 5. Evaluation (evals)
Three labelled sets, each: a watchlist plus query cases (true variants that must hit, and look-alike non-matches that must not).
| Set | Purpose | Result |
|---|---|---|
| dev | developed against, so it will look good | recall 1484/1484, false alerts 1/95 |
| hold-out 1 | used to tune, so only semi-independent | 134/134, false alerts 1/83 |
| hold-out 2 | written fresh, first-run honest score | first run 91%, after fixes 97/100, false alerts 0/70 |
Discipline: a set that has been tuned against is relabelled "dev". Only untouched sets give a real estimate. CI gates fail the build if dev recall < 99% or FP > 2%, hold-out1 < 99%, hold-out2 < 95%.
Real-list robustness (`scripts/validate_real_lists.py`): samples 100 real records per list and damages the name (substitution, deletion, transposition, reversed order, uppercase without diacritics, dropped middle name, native-script query), then checks the true record is still found. Results are in `docs/evidence/`.
Stated limits: test sets are written by the same author; no real customer traffic; known false positives such as "Mohammed Ali" against long Arabic names remain because common-token weighting is not built yet.

## 6. How to improve search next (ordered by value)
1. **Token-frequency (IDF) weighting**: matching "Mohammed" should count for less than matching "Rashidov". Biggest single fix for false positives.
2. **Per-region name rules**: Spanish double surnames, Icelandic patronymics, Chinese order, Arabic nasab chains.
3. **Alias expansion from the lists themselves**: use list-provided aka names and learn equivalences from them.
4. **Threshold tuning per tenant from analyst outcomes**: use confirmed/false decisions as labels, measure precision and recall at each threshold, change only with dual approval.
5. **Learned re-ranker** on top of the explainable score, only if it can still emit reason codes.
6. **More sets**: a larger independent hold-out, per-language sets (Arabic, Persian, Cyrillic, Chinese), refreshed quarterly.
7. **Prebuilt index** persisted in the database if cold starts on the free tier stay slow.
