"""Transliteration-tolerant phonetic key.

Names on sanctions and PEP lists are often transliterated from Arabic,
Cyrillic, Devanagari or Chinese, so one person appears as Muhammad /
Mohammed / Mohamad, Aleksandr / Alexander, Yevgeny / Evgeniy.

`translit_key` reduces a token to a consonant skeleton so those variants
collide, while names that only look similar on the surface usually do not.
It is a simple, explainable rule set, not a full Double Metaphone.
"""

from __future__ import annotations

from functools import lru_cache

import re

# Applied in order. Multi-letter groups first.
_REWRITES = [
    ("tsch", "c"), ("dzh", "j"), ("zh", "j"), ("dj", "j"),
    ("kh", "k"), ("gh", "g"), ("ph", "f"), ("th", "t"),
    ("sch", "s"), ("sh", "s"), ("ch", "c"), ("ck", "k"),
    ("ts", "s"), ("tz", "s"), ("eu", "u"),
    ("x", "ks"), ("q", "k"), ("w", "v"), ("y", "i"),
    ("c", "k"), ("z", "s"),
]

_VOWELS = set("aeiou")
_VOWEL_CLASS = {"a": "A", "e": "E", "i": "E", "o": "O", "u": "O"}


@lru_cache(maxsize=100000)
def translit_key(token: str) -> str:
    if not token:
        return ""
    t = token.lower()
    if t.isdigit():
        return t
    for src, dst in _REWRITES:
        t = t.replace(src, dst)
    # Doubled letters are a spelling choice: Mohammed -> Mohamed.
    t = re.sub(r"(.)\1+", r"\1", t)
    first, rest = t[0], t[1:]
    # 'h' is kept only between two vowels (Muhammad keeps it, Mahmoud and
    # Ahmed lose it), so Muhammad and Mahmoud stay distinct.
    kept = []
    for i, ch in enumerate(rest):
        if ch == "h":
            prev = t[i]          # character before this one in t
            nxt = rest[i + 1] if i + 1 < len(rest) else ""
            if not (prev in _VOWELS and nxt in _VOWELS):
                continue
        kept.append(ch)
    # Leading vowel class is kept (Ahmed / Ehmed / Ahmad all start with a vowel);
    # later vowels are dropped.
    head = "a" if first in _VOWELS else first
    skeleton = head + "".join(ch for ch in kept if ch not in _VOWELS)
    # The first vowel's class separates names that share consonants but are
    # different names (Hassan / Hussein, Hasan / Husayn) while still joining
    # spelling variants (Mohammed / Muhammad: o and u are one class).
    vowel = next((ch for ch in t if ch in _VOWELS), "")
    return f"{skeleton}:{_VOWEL_CLASS.get(vowel, '-')}"


_CONS_REWRITES = [("dzh", "j"), ("zh", "j"), ("dj", "j"), ("kh", "h"), ("gh", "g"), ("ph", "f"), ("th", "t"),
                  ("sch", "s"), ("sh", "s"), ("ch", "c"), ("ck", "k"), ("ts", "s"), ("tz", "s"), ("x", "ks"),
                  ("q", "k"), ("w", "v"), ("c", "k"), ("z", "s")]


@lru_cache(maxsize=100000)
def cons_key(token: str, loose: bool = False) -> str:
    """Consonant skeleton. With loose=True also ignores v/w (Arabic waw is a vowel or a consonant) and 'h'
    after a vowel at the end (Allah, Hezbollah): used only when one side is written without vowels."""
    t = token.lower()
    for src, dst in _CONS_REWRITES:
        t = t.replace(src, dst)
    t = re.sub(r"(.)\1+", r"\1", t)
    if loose:
        t = re.sub(r"[vw]", "", t)
    t = re.sub(r"[aeiouy]", "", t)
    if loose and t.endswith("h") and len(t) > 2:
        t = t[:-1]
    return t


@lru_cache(maxsize=100000)
def has_vowel(token: str) -> bool:
    return any(ch in _VOWELS for ch in token.lower())


@lru_cache(maxsize=100000)
def first_vowel_class(token: str) -> str:
    v = next((ch for ch in token.lower() if ch in _VOWELS), "")
    return _VOWEL_CLASS.get(v, "-")


_COARSE_CLASS = {"g": "K", "k": "K", "q": "K", "c": "K", "d": "T", "t": "T", "b": "P", "p": "P",
                 "f": "F", "v": "F", "w": "F", "s": "S", "z": "S", "j": "J"}


@lru_cache(maxsize=100000)
def coarse_key(token: str) -> str:
    """Sound-alike skeleton that merges k/g/q, d/t, b/p, f/v and s/z, and ignores vowels and h.
    Catches spellings such as Gaddafi / Khadafy / Qadhafi / Kadhafi. Used only together with the same
    first vowel class and at least three consonants, so it stays selective."""
    t = token.lower()
    for src, dst in (("kh", "k"), ("gh", "g"), ("dh", "d"), ("th", "t"), ("sh", "s"), ("ch", "c"), ("ph", "f"), ("x", "ks")):
        t = t.replace(src, dst)
    out = [_COARSE_CLASS.get(ch, ch) for ch in t if ch not in "aeiouyh"]
    return re.sub(r"(.)\1+", r"\1", "".join(out))
