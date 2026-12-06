# Match codes

Every score the engine produces carries the codes below, so a reviewer sees *why* a name was raised and a client can tune thresholds against evidence. This file is generated from `amlscreen/codes.py` (`python -m amlscreen codes` prints the same list).

## Name evidence

| Code | Meaning |
|---|---|
| `EXACT` | Names identical after removing case, accents, punctuation and titles. |
| `SPACING` | Same letters, different spacing (Abdul Rahman / Abdulrahman). |
| `TOKEN_REORDER` | Same name parts in a different order (surname first). |
| `TRANSLIT_VARIANT` | Different transliteration of the same name (Mohammed / Muhammad). |
| `FUZZY_SPELLING` | Close spelling, likely a typo or variant (Jaro-Winkler). |
| `INITIAL` | An initial matches a full name part (J. / John). |
| `ABBREVIATION` | A known abbreviation was expanded (Mohd -> Muhammad). |
| `MISSING_TOKEN` | One name has extra parts, e.g. a middle name or patronymic (half penalty). |
| `UNMATCHED_TOKEN` | A name part on the shorter side has no counterpart (full penalty). |
| `SINGLE_TOKEN_ONLY` | Only one name part lines up; score capped to avoid surname-only hits. |
| `ALIAS` | Matched an alias (a.k.a.) rather than the primary name. |

## Date of birth and nationality

| Code | Meaning |
|---|---|
| `DOB_MATCH` | Date of birth matches exactly (+5). |
| `DOB_YEAR_MATCH` | Only the year can be compared and it matches (0). |
| `DOB_PARTIAL` | Same birth year, different day (-5). |
| `DOB_NEAR` | Birth years one apart (-5): possible data-entry error. |
| `DOB_MISMATCH` | Birth dates clearly different (-25): strong evidence of a different person. |
| `DOB_NOT_COMPARED` | No date of birth on one side; name evidence only. |
| `NAT_MATCH` | Nationality matches (+3). |
| `NAT_MISMATCH` | Nationality differs (-10). |

## Policy

| Code | Meaning |
|---|---|
| `HELD_FOR_REVIEW` | Client policy does not let DOB/nationality evidence alone clear a strong name match. |

## How the name score is built

1. Both names are normalised: case, accents and punctuation removed; titles (Dr, Smt, Sheikh) or legal forms (LLC, JSC, Ltd) dropped; known abbreviations expanded (Mohd → Muhammad).
2. Identical → 100. Identical apart from spacing or particles (al-, bin, van der) → 98. Same parts in another order → 97.
3. Otherwise each name part is paired with its best counterpart: exact 1.00, transliteration variant 0.90, spelling variant up to 0.92 (Jaro-Winkler ≥ 0.88, ≥ 0.93 for parts of four letters or fewer), initial 0.85. Pairs below 0.85 do not count.
4. Score = 100 × sum of pair scores ÷ (parts in the shorter name + half the extra parts in the longer one). A missing middle name or patronymic costs half; a part with no counterpart costs in full.
5. If both names have two or more parts but only one lines up, the score is capped at 60, so a shared surname alone never reaches review.
6. Date of birth and nationality then move the score (see table above), and the client policy decides the outcome.

## Fraud Hunter reason codes
Separate from name matching. See `docs/FRAUD_HUNTER.md` section 4 for the full list and weights.
