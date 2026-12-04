"""Transliteration-tolerant phonetic key.

Names on sanctions and PEP lists are often transliterated from Arabic,
Cyrillic, Devanagari or Chinese, so one person appears as Muhammad /
Mohammed / Mohamad, Aleksandr / Alexander, Yevgeny / Evgeniy.

`translit_key` reduces a token to a consonant skeleton so those variants
collide, while names that only look similar on the surface usually do not.
It is a simple, explainable rule set, not a full Double Metaphone.
"""

from __future__ import annotations

import re

# Applied in order. Multi-letter groups first.
_REWRITES = [
    ("dzh", "j"), ("zh", "j"), ("dj", "j"),
    ("kh", "k"), ("gh", "g"), ("ph", "f"), ("th", "t"),
    ("sch", "s"), ("sh", "s"), ("ch", "c"), ("ck", "k"),
    ("ts", "c"), ("tz", "c"),
    ("x", "ks"), ("q", "k"), ("w", "v"), ("y", "i"),
    ("c", "k"), ("z", "s"),
]

_VOWELS = set("aeiou")
_VOWEL_CLASS = {"a": "A", "e": "E", "i": "E", "o": "O", "u": "O"}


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
