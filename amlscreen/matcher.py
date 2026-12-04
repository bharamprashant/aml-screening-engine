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
from .phonetic import translit_key
from .similarity import jaro_winkler

TOKEN_MATCH_FLOOR = 0.85     # a token pair below this is not counted as matched
FUZZY_FLOOR = 0.88           # Jaro-Winkler needed for a spelling variant
SHORT_FUZZY_FLOOR = 0.93     # stricter for tokens of 4 letters or fewer
SINGLE_TOKEN_CAP = 60.0      # max score when only one token lines up


@dataclass
class NameComparison:
    score: float
    codes: list[str]
    explanation: list[str]


def _token_similarity(a: str, b: str) -> tuple[float, str | None]:
    if a == b:
        return 1.0, None
    if (len(a) == 1 or len(b) == 1) and a[0] == b[0]:
        return 0.85, C.INITIAL
    ka, kb = translit_key(a), translit_key(b)
    if ka == kb and len(ka.split(":")[0]) >= 2:
        return 0.90, C.TRANSLIT_VARIANT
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
        other_keys = {translit_key(t) for t in other} | set(other)
        long_other = [t for t in other if len(t) >= 8]
        out, i = [], 0
        while i < len(side):
            if i + 1 < len(side):
                joined = side[i] + side[i + 1]
                if (joined in other_keys or translit_key(joined) in other_keys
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
    q, c, merged = _merge_split_tokens(q, c)
    if sorted(q) == sorted(c):
        if merged:
            return NameComparison(97.0, [C.SPACING], ["same name parts once split tokens are joined"])
        return NameComparison(97.0, [C.TOKEN_REORDER], ["same tokens in a different order"])

    # Greedy alignment: best-scoring token pairs first.
    pairs = []
    for i, a in enumerate(q):
        for j, b in enumerate(c):
            sim, code = _token_similarity(a, b)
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
    denom = short_len + 0.5 * (long_len - short_len)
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
        explanation.append(f"{long_len - short_len} extra token(s) in the longer name (half penalty)")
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
