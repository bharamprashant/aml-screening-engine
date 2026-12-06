"""Match codes: the reasons attached to every score.

Kept in one place so the review UI, the audit log and the docs
(docs/MATCH_CODES.md) all use the same vocabulary.
"""

# Name evidence
EXACT = "EXACT"
SPACING = "SPACING"
TOKEN_REORDER = "TOKEN_REORDER"
TRANSLIT_VARIANT = "TRANSLIT_VARIANT"
FUZZY_SPELLING = "FUZZY_SPELLING"
INITIAL = "INITIAL"
ABBREVIATION = "ABBREVIATION"
MISSING_TOKEN = "MISSING_TOKEN"
UNMATCHED_TOKEN = "UNMATCHED_TOKEN"
SINGLE_TOKEN_ONLY = "SINGLE_TOKEN_ONLY"
ALIAS = "ALIAS"
NAME_EQUIVALENT = "NAME_EQUIVALENT"
UNVOWELLED_MATCH = "UNVOWELLED_MATCH"
DOB_FORMAT_SWAP = "DOB_FORMAT_SWAP"

# Secondary evidence
DOB_MATCH = "DOB_MATCH"
DOB_YEAR_MATCH = "DOB_YEAR_MATCH"
DOB_PARTIAL = "DOB_PARTIAL"
DOB_NEAR = "DOB_NEAR"
DOB_MISMATCH = "DOB_MISMATCH"
DOB_NOT_COMPARED = "DOB_NOT_COMPARED"
NAT_MATCH = "NAT_MATCH"
NAT_MISMATCH = "NAT_MISMATCH"

# Policy
HELD_FOR_REVIEW = "HELD_FOR_REVIEW"

DESCRIPTIONS = {
    EXACT: "Names identical after removing case, accents, punctuation and titles.",
    SPACING: "Same letters, different spacing (Abdul Rahman / Abdulrahman).",
    TOKEN_REORDER: "Same name parts in a different order (surname first).",
    TRANSLIT_VARIANT: "Different transliteration of the same name (Mohammed / Muhammad).",
    FUZZY_SPELLING: "Close spelling, likely a typo or variant (Jaro-Winkler).",
    NAME_EQUIVALENT: "Same given name in another language or as a nickname (Bill / William, Pierre / Peter).",
    UNVOWELLED_MATCH: "Matches on consonants because one side is written without vowels (Arabic, Hebrew, Persian script).",
    DOB_FORMAT_SWAP: "Day and month look swapped (DD/MM versus MM/DD); treated as a format difference, not a contradiction.",
    INITIAL: "An initial matches a full name part (J. / John).",
    ABBREVIATION: "A known abbreviation was expanded (Mohd -> Muhammad).",
    MISSING_TOKEN: "One name has extra parts, e.g. a middle name or patronymic (half penalty).",
    UNMATCHED_TOKEN: "A name part on the shorter side has no counterpart (full penalty).",
    SINGLE_TOKEN_ONLY: "Only one name part lines up; score capped to avoid surname-only hits.",
    ALIAS: "Matched an alias (a.k.a.) rather than the primary name.",
    DOB_MATCH: "Date of birth matches exactly (+5).",
    DOB_YEAR_MATCH: "Only the year can be compared and it matches (0).",
    DOB_PARTIAL: "Same birth year, different day (-5).",
    DOB_NEAR: "Birth years one apart (-5): possible data-entry error.",
    DOB_MISMATCH: "Birth dates clearly different (-25): strong evidence of a different person.",
    DOB_NOT_COMPARED: "No date of birth on one side; name evidence only.",
    NAT_MATCH: "Nationality matches (+3).",
    NAT_MISMATCH: "Nationality differs (-10).",
    HELD_FOR_REVIEW: "Client policy does not let DOB/nationality evidence alone clear a strong name match.",
}
