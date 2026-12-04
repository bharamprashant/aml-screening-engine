"""Data shapes shared across the engine."""

from __future__ import annotations

from dataclasses import dataclass, field, asdict


@dataclass(frozen=True)
class WatchlistEntry:
    entry_id: str
    list_source: str              # e.g. "SYNTH-SANCTIONS", "SYNTH-PEP"
    entity_type: str              # "individual" | "entity"
    name: str
    aliases: tuple[str, ...] = ()
    dobs: tuple[str, ...] = ()    # "YYYY-MM-DD" or "YYYY"
    nationalities: tuple[str, ...] = ()  # ISO 3166 alpha-2
    program: str = ""             # sanctions programme or PEP role
    category: str = "sanctions"   # "sanctions" | "pep" | "ctf"

    def names(self) -> list[tuple[str, bool]]:
        """(name, is_alias) pairs."""
        return [(self.name, False)] + [(a, True) for a in self.aliases]


@dataclass(frozen=True)
class Subject:
    """The customer (or counterparty) being screened."""
    subject_id: str
    name: str
    entity_type: str = "individual"
    dob: str = ""
    nationality: str = ""


@dataclass
class MatchResult:
    entry_id: str
    list_source: str
    category: str
    matched_name: str
    name_score: float             # 0-100, name evidence only
    final_score: float            # 0-100, after DOB / nationality evidence
    codes: list[str] = field(default_factory=list)
    explanation: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ScreeningDecision:
    subject_id: str
    client_id: str
    outcome: str                  # "NO_MATCH" | "POTENTIAL_MATCH" | "STRONG_MATCH"
    top_score: float
    matches: list[MatchResult]
    list_version: str
    policy_version: str
    suppressed: list[str] = field(default_factory=list)  # entry_ids cleared earlier, unchanged since

    def to_dict(self) -> dict:
        d = asdict(self)
        d["matches"] = [m.to_dict() for m in self.matches]
        return d
