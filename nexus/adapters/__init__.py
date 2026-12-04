"""Official public sanctions-list adapters.

Each adapter turns one authority's published file into a `Snapshot` of `SourceRecord`s.
Rules:
* Parse with defusedxml (no entity expansion, no external entities) and a size cap.
* Keep the authority's own IDs (`entity_ref = "<AUTH>:<id>"`). Records from different
  authorities are never merged automatically; cross-list linking is a reviewed step.
* Never invent fields. If the source gives a country name, map it to ISO 3166 alpha-2
  where unambiguous and keep the raw value in the record otherwise.
* Raw lists are downloaded at run time and are not committed to the repository.
  Licence and reuse notes per source: docs/sources/LICENCE_REGISTER.md.
"""

from __future__ import annotations

import re

import pycountry

MAX_BYTES = 200 * 1024 * 1024

_OVERRIDES = {
    "iran (islamic republic of)": "IR", "iran": "IR", "bolivia (plurinational state of)": "BO",
    "venezuela (bolivarian republic of)": "VE", "republic of korea": "KR", "korea, north": "KP",
    "democratic republic of the congo": "CD", "united states": "US", "russia": "RU", "syria": "SY",
    "türkiye": "TR", "turkey": "TR", "the former yugoslav republic of macedonia": "MK",
    "palestinian": "PS", "state of palestine": "PS", "kosovo": "XK",
}


def country_code(name: str | None) -> str | None:
    if not name:
        return None
    n = name.strip()
    if re.fullmatch(r"[A-Z]{2}", n):
        return n
    low = n.lower()
    if low in _OVERRIDES:
        return _OVERRIDES[low]
    for candidate in (n, re.sub(r"\s*\(.*?\)", "", n)):
        try:
            return pycountry.countries.lookup(candidate).alpha_2
        except LookupError:
            continue
    return None


def local(tag: str) -> str:
    """Tag name without XML namespace."""
    return tag.rsplit("}", 1)[-1]


def text(el, name: str) -> str:
    for ch in el:
        if local(ch.tag) == name:
            return (ch.text or "").strip()
    return ""


def children(el, name: str):
    return [ch for ch in el if local(ch.tag) == name]


def descendants(el, name: str):
    return [d for d in el.iter() if local(d.tag) == name]


def join_name(*parts: str) -> str:
    return re.sub(r"\s+", " ", " ".join(p for p in parts if p)).strip()
