"""Name normalisation.

Every comparison starts here. Two names that differ only in accents, case,
punctuation, honorifics or legal-form suffixes should come out identical.

The rules are deliberately small and readable: a compliance analyst should be
able to read this file and say whether a rule is right for their market.
"""

from __future__ import annotations

import re
import unicodedata

try:  # optional: transliterates non-Latin scripts (Cyrillic, Greek, Arabic, CJK...) to ASCII. ISC licence.
    from anyascii import anyascii as _to_ascii
except ImportError:  # the engine still works on Latin-script names without it
    _to_ascii = None

# Letters that NFKD does not decompose into a base letter + accent.
_SPECIAL_LETTERS = {
    "ß": "ss", "ø": "o", "æ": "ae", "œ": "oe", "ł": "l", "đ": "d",
    "ð": "d", "þ": "th", "ı": "i", "ħ": "h",
}

# Dropped when the name still has at least one other token.
HONORIFICS = {
    "mr", "mrs", "ms", "miss", "mx", "dr", "prof", "sir", "dame",
    "shri", "sri", "smt", "kumari", "km", "sheikh", "shaikh", "haji", "hajji",
    "mullah", "general", "gen", "col", "colonel", "capt", "captain",
}

# Ignored when aligning tokens: they carry little identity information and
# are written inconsistently ("bin" / "ibn" / "ben", "van der" / "vander").
PARTICLES = {
    "al", "el", "ul", "bin", "ibn", "ben", "bint", "binti", "binte",
    "van", "von", "der", "den", "de", "da", "di", "del", "della", "la", "le",
    "dos", "das", "do", "y",
}

# Legal-form suffixes removed from entity (company) names.
LEGAL_FORMS = {
    "ltd", "limited", "llc", "llp", "lp", "inc", "incorporated", "corp",
    "corporation", "co", "company", "plc", "pvt", "private", "pte", "gmbh",
    "ag", "ab", "sa", "sarl", "srl", "spa", "bv", "nv", "oy", "as", "asa",
    "jsc", "ojsc", "pjsc", "ooo", "zao", "oao", "fze", "fzco", "fzc", "fzllc",
    "trading", "group", "holding", "holdings", "the",
}

# Abbreviations that stand for a full given name.
ABBREVIATIONS = {
    "mohd": "muhammad", "muhd": "muhammad", "md": "muhammad", "mohmd": "muhammad",
    "abd": "abdul", "abdel": "abdul", "abdal": "abdul",
}


def fold(text: str) -> str:
    """Lower-case, strip accents and punctuation, collapse whitespace."""
    if not text:
        return ""
    text = text.lower()
    text = "".join(_SPECIAL_LETTERS.get(ch, ch) for ch in text)
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    if _to_ascii is not None and not text.isascii():
        text = _to_ascii(text).lower()
    # Arabic article written joined with a hyphen or apostrophe: "al-Rashid".
    text = re.sub(r"\b(al|el|ul)[-'’`]", "", text)
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _join_letter_runs(toks: list[str]) -> list[str]:
    out: list[str] = []
    run: list[str] = []
    for t in toks + [""]:
        if len(t) == 1:
            run.append(t)
            continue
        if run:
            out.append("".join(run))
            run = []
        if t:
            out.append(t)
    return out


def tokens(name: str, entity_type: str = "individual") -> list[str]:
    """Normalised tokens, with honorifics/legal forms removed and abbreviations expanded."""
    toks = fold(name).split()
    if entity_type == "entity":
        toks = _join_letter_runs(toks)  # "L.L.C." -> "llc", "P.J.S.C." -> "pjsc"
    drop = LEGAL_FORMS if entity_type == "entity" else HONORIFICS
    kept = [t for t in toks if t not in drop]
    if not kept:  # never reduce a name to nothing
        kept = toks
    return [ABBREVIATIONS.get(t, t) for t in kept]


def core_tokens(name: str, entity_type: str = "individual") -> list[str]:
    """Tokens used for alignment: particles removed (unless that empties the name)."""
    toks = tokens(name, entity_type)
    core = [t for t in toks if t not in PARTICLES]
    return core or toks


def was_abbreviated(name: str) -> bool:
    return any(t in ABBREVIATIONS for t in fold(name).split())
