"""Name normalisation.

Every comparison starts here. Two names that differ only in accents, case,
punctuation, honorifics or legal-form suffixes should come out identical.

The rules are deliberately small and readable: a compliance analyst should be
able to read this file and say whether a rule is right for their market.
"""

from __future__ import annotations

from functools import lru_cache

import re
import unicodedata

from .similarity import dl_distance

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
    "seyyed", "sayyid", "sayyed", "sayed", "seyed", "syed", "ayatollah", "hojatoleslam", "imam",
    "president", "minister", "prime", "senior", "lieutenant", "lt", "major", "maj", "brigadier", "admiral",
    "commander", "king", "prince", "princess", "queen", "emir", "amir", "sultan", "sheikha", "hajj",
    "alhaji", "alhaja", "begum", "dato", "datuk", "herr", "frau", "fru", "senor", "sra", "srta", "mme", "mlle",
    "monsieur", "madame", "signor", "signora", "jr", "sr", "ii", "iii", "iv", "phd",
}

# Ignored when aligning tokens: they carry little identity information and
# are written inconsistently ("bin" / "ibn" / "ben", "van der" / "vander").
PARTICLES = {
    "al", "el", "ul", "bin", "bn", "ibn", "ben", "bint", "binti", "binte",
    "van", "von", "der", "den", "de", "da", "di", "del", "della", "la", "le",
    "dos", "das", "do", "y",
}

# Legal-form suffixes removed from entity (company) names.
LEGAL_FORMS = {
    "ltd", "limited", "llc", "llp", "lp", "inc", "incorporated", "corp",
    "corporation", "co", "company", "plc", "pvt", "private", "pte", "gmbh",
    "ag", "ab", "sa", "sarl", "srl", "spa", "bv", "nv", "oy", "as", "asa",
    "jsc", "ojsc", "pjsc", "ooo", "zao", "oao", "fze", "fzco", "fzc", "fzllc",
    "trading", "group", "holding", "holdings", "the", "of", "and", "organization", "organisation",
    "bhd", "sdn", "kk", "kabushiki", "kaisha", "pty", "oyj", "aktiebolag", "aktiengesellschaft", "kft",
    "doo", "ltda", "sas", "eurl", "ug", "kg", "cv", "vof", "zoo", "sp", "pao", "ao", "gruppa", "kompaniya", "kompania",
    "establishment", "free", "zone", "enterprise", "enterprises", "military",
    "public", "joint", "stock", "liability", "partnership", "open", "closed", "anonymous",
}
# Words that carry no identity: a typo of one of these is still ignored ("Gruup", "Holdng").
WEAK_WORDS = ("group", "company", "holding", "holdings", "trading", "limited", "corporation", "organization", "incorporated")

# Abbreviations that stand for a full given name.
ABBREVIATIONS = {
    "laboratory": "lab", "laboratories": "lab", "labs": "lab", "airlines": "air", "airways": "air", "aviation": "air",
    "mohd": "muhammad", "muhd": "muhammad", "md": "muhammad", "mohmd": "muhammad",
    "abd": "abdul", "abdel": "abdul", "abdal": "abdul",
}


_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af\uf900-\ufaff]")
_ARABIC = re.compile(r"[\u0600-\u06ff\u0750-\u077f\u08a0-\u08ff\ufb50-\ufdff\ufe70-\ufeff]")

# Arabic-script letters (Arabic, Persian, Urdu) to a Latin consonant skeleton. Short vowels are not written in
# these scripts, so none are invented; matching against vowelled Latin spellings is done on consonants.
_AR = {"ب": "b", "پ": "p", "ت": "t", "ث": "th", "ج": "j", "چ": "ch", "ح": "h", "خ": "kh", "د": "d", "ذ": "z",
       "ر": "r", "ز": "z", "ژ": "zh", "س": "s", "ش": "sh", "ص": "s", "ض": "d", "ط": "t", "ظ": "z", "ع": "",
       "غ": "gh", "ف": "f", "ڤ": "v", "ق": "q", "ك": "k", "ک": "k", "گ": "g", "ل": "l", "م": "m", "ن": "n",
       "ه": "h", "ہ": "h", "ھ": "h", "و": "w", "ؤ": "w", "ي": "y", "ى": "y", "ی": "y", "ئ": "y", "ے": "y",
       "ة": "", "ء": "", "أ": "", "إ": "", "آ": "", "ا": "", "ٱ": "", "ۀ": "", "ں": "n", "ټ": "t", "ڈ": "d", "ڑ": "r"}
_AR_DROP = re.compile("[\u064b-\u065f\u0670\u0640\u200c\u200d]")


def _romanise_arabic_script(text: str) -> str:
    out = []
    for word in _AR_DROP.sub("", text).split():
        if word in ("الله", "عبدالله"):
            out.append("allah" if word == "الله" else "abdallah")
            continue
        if word in ("آل", "ال"):                          # Al (family of) / the article on its own
            out.append("al")
            continue
        prefix = ""
        if word.startswith("عبدال") and len(word) > 6:    # Abd al-Rahman written joined -> abdul + rahman
            prefix, word = "abdul", word[5:]
        elif word.startswith("ال") and len(word) > 3:     # the article al-
            word = word[2:]
        if not prefix and word.startswith("ع") and len(word) > 1:   # ayn at the start is a vowel: Abd, Ali, Omar
            prefix, word = "a", word[1:]
        out.append(prefix + "".join(_AR.get(ch, ch) for ch in word))
    return " ".join(out)


@lru_cache(maxsize=100000)
def fold(text: str) -> str:
    """Lower-case, strip accents and punctuation, collapse whitespace."""
    if not text:
        return ""
    if _ARABIC.search(text):
        text = _romanise_arabic_script(text)
    if _CJK.search(text) and _to_ascii is not None:
        # Chinese/Korean/Japanese syllables come out as XiJinPing / GimJeongEun: split them, so
        # "Xi Jinping", "Xi Jin Ping" and the Chinese text all compare as the same name.
        text = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", _to_ascii(text))
    text = text.lower()
    text = "".join(_SPECIAL_LETTERS.get(ch, ch) for ch in text)
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    if _to_ascii is not None and not text.isascii():
        text = _to_ascii(text).lower()
    # Arabic article written joined with a hyphen or apostrophe: "al-Rashid".
    text = re.sub(r"\b(al|el|ul)[-'’`]", "", text)
    text = re.sub(r"\b(az|as|ar|ash|at|ad|an|adh|ath|ez|es|er|esh|et|ed|en)-(?=[a-z])", "", text)  # assimilated article: az-Zawahiri
    text = re.sub(r"(?<=[a-z])['’`ʼʻʹʾʿ](?=[a-z])", "", text)   # Qa'ida, Grigor'evich, O'Connor: join, don't split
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


def is_legal_form(tok: str) -> bool:
    """A legal-form or filler word, including a one-letter typo of a weak word ("Gruup")."""
    if tok in LEGAL_FORMS:
        return True
    if len(tok) >= 4:
        for w in WEAK_WORDS:
            if abs(len(tok) - len(w)) <= 1 and dl_distance(tok, w, 1) <= 1 and (len(tok) >= 5 or tok[0] == w[0]):
                return True
    return False


def tokens(name: str, entity_type: str = "individual") -> list[str]:
    """Normalised tokens, with honorifics/legal forms removed and abbreviations expanded."""
    toks = fold(name).split()
    if entity_type == "entity":
        toks = _join_letter_runs(toks)  # "L.L.C." -> "llc", "P.J.S.C." -> "pjsc"
    if entity_type == "entity":
        kept = [t for t in toks if not is_legal_form(t)]
    else:
        kept = [t for t in toks if t not in HONORIFICS]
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
