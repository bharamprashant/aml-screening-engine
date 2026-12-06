"""Explainable name matching.

`compare_names` returns a score and the *reasons* for it (match codes), so an
analyst reviewing a potential match sees why it was raised, and so a client can
argue about a threshold with evidence instead of a black-box number.

`apply_secondary_evidence` then moves the score up or down using date of birth
and nationality, which is where most false positives on common names are cleared.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import codes as C
from .models import MatchResult, Subject, WatchlistEntry
from .normalize import core_tokens, fold, tokens, was_abbreviated
from . import names as given_names
from .phonetic import coarse_key, cons_key, first_vowel_class, has_vowel, translit_key
from .similarity import dl_distance, jaro_winkler

TOKEN_MATCH_FLOOR = 0.85     # a token pair below this is not counted as matched
FUZZY_FLOOR = 0.88           # Jaro-Winkler needed for a spelling variant
SHORT_FUZZY_FLOOR = 0.93     # stricter for tokens of 4 letters or fewer
SINGLE_TOKEN_CAP = 60.0      # max score when only one token lines up


@dataclass
class NameComparison:
    score: float
    codes: list[str]
    explanation: list[str]


_PARTICLE_PREFIXES = ("bin", "ben", "ibn", "bint", "al", "el", "vander", "vanden", "vonder", "dela", "del", "de", "la", "van", "von", "der", "ten", "ter", "di", "da")


def _length_ok(a: str, b: str) -> bool:
    """A prefix is not a spelling variant: 'lukas' is not 'lukashenko', 'vlad' is not 'vladimir'."""
    return min(len(a), len(b)) / max(len(a), len(b)) >= 0.72


def _token_similarity(a: str, b: str, entity: bool = False) -> tuple[float, str | None]:
    if a == b:
        return 1.0, None
    if (len(a) == 1 or len(b) == 1) and a[0] == b[0]:
        return 0.85, C.INITIAL
    if given_names.equivalent(a, b):
        return 0.90, C.NAME_EQUIVALENT
    ka, kb = translit_key(a), translit_key(b)
    if ka == kb and len(ka.split(":")[0]) >= 2:
        return 0.90, C.TRANSLIT_VARIANT
    if entity and min(len(a), len(b)) >= 4 and (a.startswith(b) or b.startswith(a)):   # Tech / Technologies, Corp / Corporation
        return 0.85, C.ABBREVIATION
    # Particle written joined to the name: Benali / Bin Ali, Almasri / Masri.
    for x, y in ((a, b), (b, a)):
        for p in _PARTICLE_PREFIXES:
            if x.startswith(p) and len(x) - len(p) >= 3 and (x[len(p):] == y or translit_key(x[len(p):]) == translit_key(y)):
                return 0.92, C.SPACING
    # One side written without vowels (Arabic, Persian, Hebrew script): compare consonants.
    if (not has_vowel(a) or not has_vowel(b)) and min(len(a), len(b)) >= 2:
        ca, cb = cons_key(a, loose=True), cons_key(b, loose=True)
        if len(ca) >= 2 and ca == cb:
            return 0.88, C.UNVOWELLED_MATCH
    # Same consonants and same first vowel: Russian/German/Arabic renderings of one name (Zavakhiri / Zawahiri).
    if len(a) >= 4 and len(b) >= 4 and cons_key(a) == cons_key(b) and len(cons_key(a)) >= 3 \
            and first_vowel_class(a) == first_vowel_class(b):
        return 0.88, C.TRANSLIT_VARIANT
    if len(a) >= 4 and len(b) >= 4 and len(coarse_key(a)) >= 3 and coarse_key(a) == coarse_key(b) \
            and first_vowel_class(a) == first_vowel_class(b):
        return 0.86, C.TRANSLIT_VARIANT         # Gaddafi / Khadafy / Qadhafi
    if not _length_ok(a, b):
        return 0.0, None
    # One typo (substitution, insertion, deletion or swap) in a name of five letters or more; two in nine or more.
    longest = max(len(a), len(b))
    if longest >= 5:
        d = dl_distance(a, b, 2)
        if d == 1 or (d == 2 and longest >= 9):
            return 0.90 if d == 1 else 0.88, C.FUZZY_SPELLING
    jw = jaro_winkler(a, b)
    floor = SHORT_FUZZY_FLOOR if min(len(a), len(b)) <= 4 else FUZZY_FLOOR
    if jw >= floor:
        return min(jw, 0.92), C.FUZZY_SPELLING
    return jw, None


def _merge_split_tokens(q: list[str], c: list[str]) -> tuple[list[str], list[str], bool]:
    """Join adjacent tokens on one side when the joined form appears on the other
    side, exactly or as a transliteration variant (Abdul Rahman / Abdulrahman)."""
    merged = False

    def merge(side: list[str], other: list[str]) -> list[str]:
        nonlocal merged
        long_other = [t for t in other if len(t) >= 8]
        out, i = [], 0
        while i < len(side):
            if i + 1 < len(side):
                joined = side[i] + side[i + 1]
                near = [t for t in other if abs(len(joined) - len(t)) <= 1]      # same length: a join, not a different word
                jk = translit_key(joined)
                parts_long = min(len(side[i]), len(side[i + 1])) >= 3             # "Yi" + "Wang" is two names, not one
                if (any(joined == t or (parts_long and jk == translit_key(t)) for t in near)
                        or (len(joined) >= 5 and any(not has_vowel(t) and cons_key(joined, True) == cons_key(t, True)
                                                     for t in other if abs(len(joined) - len(t)) <= 4))
                        or any(abs(len(joined) - len(t)) <= 2 and jaro_winkler(joined, t) >= 0.92
                               for t in long_other)):
                    out.append(joined)
                    merged = True
                    i += 2
                    continue
            out.append(side[i])
            i += 1
        return out

    q = merge(q, c)
    c = merge(c, q)
    return q, c, merged


def compare_names(query: str, candidate: str, entity_type: str = "individual") -> NameComparison:
    fq, fc = fold(query), fold(candidate)
    if not fq or not fc:
        return NameComparison(0.0, [], ["empty name"])
    if fq == fc:
        return NameComparison(100.0, [C.EXACT], ["names identical after normalisation"])

    abbreviated = was_abbreviated(query) or was_abbreviated(candidate)
    tq, tc = tokens(query, entity_type), tokens(candidate, entity_type)
    if tq == tc:
        if abbreviated:
            return NameComparison(99.0, [C.ABBREVIATION], ["identical once the abbreviation is expanded"])
        return NameComparison(100.0, [C.EXACT], ["identical once titles / legal forms are removed"])
    q, c = core_tokens(query, entity_type), core_tokens(candidate, entity_type)
    if "".join(q) == "".join(c) or "".join(tokens(query, entity_type)) == "".join(tokens(candidate, entity_type)):
        return NameComparison(98.0, [C.SPACING] + ([C.ABBREVIATION] if abbreviated else []),
                              ["same letters, different spacing or particles (al-, bin, van der)"])
    if sorted(q) == sorted(c):
        return NameComparison(97.0, [C.TOKEN_REORDER], ["same tokens in a different order"])
    q, c, merged = _merge_split_tokens(q, c)
    if sorted(q) == sorted(c):
        if merged:
            return NameComparison(97.0, [C.SPACING], ["same name parts once split tokens are joined"])
        return NameComparison(97.0, [C.TOKEN_REORDER], ["same tokens in a different order"])

    # Greedy alignment: best-scoring token pairs first.
    pairs = []
    for i, a in enumerate(q):
        for j, b in enumerate(c):
            sim, code = _token_similarity(a, b, entity_type == "entity")
            pairs.append((sim, i, j, code))
    pairs.sort(key=lambda p: -p[0])
    used_q, used_c, matched = set(), set(), []
    for sim, i, j, code in pairs:
        if sim < TOKEN_MATCH_FLOOR or i in used_q or j in used_c:
            continue
        used_q.add(i)
        used_c.add(j)
        matched.append((sim, i, j, code))

    short_len, long_len = min(len(q), len(c)), max(len(q), len(c))
    extra_w, cap = 0.5, None
    # Penalty for the longer name's extra parts is lighter when
    #  - an organisation is searched by its short form ("Sberbank" for "Sberbank of Russia"), or
    #  - the match is first + last name of a longer personal name (given name + one surname of two).
    if long_len > short_len and len(matched) == short_len:
        longer_is_candidate = len(c) >= len(q)
        long_idx = {m[2] if longer_is_candidate else m[1] for m in matched}
        if entity_type == "entity" and longer_is_candidate:
            extra_w = 0.25
        elif entity_type != "entity" and short_len >= 2 and 0 in long_idx and (long_len - 1 in long_idx or long_len >= 4):
            extra_w, cap = 0.3, 0.3          # long personal names (Arabic, Spanish, Russian): total penalty capped
    penalty = extra_w * (long_len - short_len)
    denom = short_len + (min(penalty, cap) if cap else penalty)
    score = 100.0 * sum(m[0] for m in matched) / denom

    codes: list[str] = []
    explanation: list[str] = []
    for sim, i, j, code in sorted(matched, key=lambda m: m[1]):
        if code:
            if code not in codes:
                codes.append(code)
            explanation.append(f"'{q[i]}' ~ '{c[j]}' ({code}, {sim:.2f})")
    if len(matched) < short_len:
        codes.append(C.UNMATCHED_TOKEN)
        explanation.append(f"{short_len - len(matched)} token(s) of the shorter name have no counterpart")
    if long_len > short_len:
        codes.append(C.MISSING_TOKEN)
        explanation.append(f"{long_len - short_len} extra token(s) in the longer name (penalty {extra_w})")
    order_q = [m[1] for m in sorted(matched, key=lambda m: m[2])]
    if order_q != sorted(order_q):
        codes.append(C.TOKEN_REORDER)
        explanation.append("tokens matched in a different order")
    if merged and C.SPACING not in codes:
        codes.append(C.SPACING)
        explanation.append("joined split name parts (Abdul Rahman / Abdulrahman)")
    if abbreviated:
        codes.append(C.ABBREVIATION)
    if min(len(q), len(c)) >= 2 and len(matched) < 2 and score > SINGLE_TOKEN_CAP:
        score = SINGLE_TOKEN_CAP
        codes.append(C.SINGLE_TOKEN_ONLY)
        explanation.append(f"only one token lines up; capped at {SINGLE_TOKEN_CAP:.0f}")
    return NameComparison(round(min(score, 99.0), 1), codes, explanation)


def _year(d: str) -> int | None:
    try:
        return int(d[:4])
    except (ValueError, TypeError):
        return None


def apply_secondary_evidence(name_score: float, subject: Subject, entry: WatchlistEntry,
                             codes: list[str], explanation: list[str]) -> float:
    score = name_score
    if subject.dob and entry.dobs:
        sy = _year(subject.dob)
        full = [d for d in entry.dobs if len(d) == 10]
        years = [y for y in (_year(d) for d in entry.dobs) if y is not None]
        if subject.dob in full:
            score += 5; codes.append(C.DOB_MATCH); explanation.append("date of birth matches (+5)")
        elif sy in years and (len(subject.dob) == 4 or any(len(d) == 4 and _year(d) == sy for d in entry.dobs)):
            codes.append(C.DOB_YEAR_MATCH); explanation.append("birth year matches (0)")
        elif sy in years:
            score -= 5; codes.append(C.DOB_PARTIAL); explanation.append("same birth year, different day (-5)")
        elif sy is not None and years and min(abs(sy - y) for y in years) == 1:
            score -= 5; codes.append(C.DOB_NEAR); explanation.append("birth year one year apart (-5)")
        elif sy is not None and years:
            score -= 25; codes.append(C.DOB_MISMATCH); explanation.append("date of birth clearly different (-25)")
    else:
        codes.append(C.DOB_NOT_COMPARED)
    if subject.nationality and entry.nationalities:
        if subject.nationality.upper() in {n.upper() for n in entry.nationalities}:
            score += 3; codes.append(C.NAT_MATCH); explanation.append("nationality matches (+3)")
        else:
            score -= 10; codes.append(C.NAT_MISMATCH); explanation.append("nationality differs (-10)")
    return round(max(0.0, min(100.0, score)), 1)


def match_entry(subject: Subject, entry: WatchlistEntry) -> MatchResult:
    best: tuple[NameComparison, str, bool] | None = None
    for name, is_alias in entry.names():
        cmp = compare_names(subject.name, name, subject.entity_type)
        if best is None or cmp.score > best[0].score:
            best = (cmp, name, is_alias)
    cmp, matched_name, is_alias = best
    codes, explanation = list(cmp.codes), list(cmp.explanation)
    if is_alias:
        codes.insert(0, C.ALIAS)
        explanation.insert(0, f"matched on alias '{matched_name}'")
    final = apply_secondary_evidence(cmp.score, subject, entry, codes, explanation)
    return MatchResult(entry.entry_id, entry.list_source, entry.category, matched_name,
                       cmp.score, final, codes, explanation)
