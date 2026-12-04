"""Loading watchlists and building the candidate index.

Lists are stored in one normalised CSV schema regardless of source, so the
matcher never needs to know whether an entry came from a sanctions list, a PEP
database or a terrorism-financing list. Converters for official lists
(OFAC SDN, UN, EU) belong in `amlscreen/sources/` and write this schema.

CSV columns:
    entry_id, list_source, category, entity_type, name,
    aliases (| separated), dobs (| separated), nationalities (| separated), program
"""

from __future__ import annotations

import csv
import hashlib
from collections import defaultdict
from pathlib import Path

from .models import WatchlistEntry
from .normalize import core_tokens
from .phonetic import translit_key

COLUMNS = ["entry_id", "list_source", "category", "entity_type", "name",
           "aliases", "dobs", "nationalities", "program"]


def _split(v: str) -> tuple[str, ...]:
    return tuple(x.strip() for x in (v or "").split("|") if x.strip())


def load_csv(path: str | Path) -> tuple[list[WatchlistEntry], str]:
    """Return entries and a list version (first 12 hex chars of the file's SHA-256)."""
    raw = Path(path).read_bytes()
    version = hashlib.sha256(raw).hexdigest()[:12]
    entries = []
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            entries.append(WatchlistEntry(
                entry_id=row["entry_id"].strip(),
                list_source=row["list_source"].strip(),
                category=row.get("category", "sanctions").strip() or "sanctions",
                entity_type=row.get("entity_type", "individual").strip() or "individual",
                name=row["name"].strip(),
                aliases=_split(row.get("aliases", "")),
                dobs=_split(row.get("dobs", "")),
                nationalities=_split(row.get("nationalities", "")),
                program=row.get("program", "").strip(),
            ))
    ids = [e.entry_id for e in entries]
    if len(ids) != len(set(ids)):
        raise ValueError(f"duplicate entry_id in {path}")
    return entries, version


def write_csv(entries: list[WatchlistEntry], path: str | Path) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(COLUMNS)
        for e in entries:
            w.writerow([e.entry_id, e.list_source, e.category, e.entity_type, e.name,
                        "|".join(e.aliases), "|".join(e.dobs), "|".join(e.nationalities), e.program])


class CandidateIndex:
    """Blocking index: only entries sharing a phonetic key or a 3-letter prefix
    with the query are scored. This keeps screening fast on large lists; the
    trade-off (a typo in the first three letters AND a different phonetic key
    is missed) is measured in the eval with `--exhaustive`."""

    def __init__(self, entries: list[WatchlistEntry]):
        self.entries = entries
        self._index: dict[str, set[int]] = defaultdict(set)
        for idx, e in enumerate(entries):
            for name, _ in e.names():
                for key in self._keys(name, e.entity_type):
                    self._index[key].add(idx)

    @staticmethod
    def _keys(name: str, entity_type: str) -> set[str]:
        keys = set()
        for t in core_tokens(name, entity_type):
            if len(t) >= 2:
                keys.add("k:" + translit_key(t))
                keys.add("p:" + t[:3])
        return keys

    def candidates(self, name: str, entity_type: str, exhaustive: bool = False) -> list[WatchlistEntry]:
        if exhaustive:
            return [e for e in self.entries if e.entity_type == entity_type]
        hits: set[int] = set()
        for key in self._keys(name, entity_type):
            hits |= self._index.get(key, set())
        return [self.entries[i] for i in sorted(hits) if self.entries[i].entity_type == entity_type]
