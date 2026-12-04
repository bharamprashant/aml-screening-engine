"""The screening engine: candidates -> scores -> client policy -> outcome."""

from __future__ import annotations

from . import codes as C
from .matcher import match_entry
from .models import ScreeningDecision, Subject, WatchlistEntry
from .policy import ClientPolicy
from .watchlist import CandidateIndex


class Screener:
    def __init__(self, entries: list[WatchlistEntry], list_version: str):
        self.entries = entries
        self.list_version = list_version
        self.index = CandidateIndex(entries)

    def screen(self, subject: Subject, policy: ClientPolicy, exhaustive: bool = False,
               min_score: float = 50.0) -> ScreeningDecision:
        results = []
        for entry in self.index.candidates(subject.name, subject.entity_type, exhaustive):
            if entry.category not in policy.categories:
                continue
            r = match_entry(subject, entry)
            if (not policy.dob_mismatch_can_clear
                    and r.name_score >= policy.review_threshold
                    and r.final_score < policy.review_threshold):
                r.final_score = float(policy.review_threshold)
                r.codes.append(C.HELD_FOR_REVIEW)
                r.explanation.append("policy: secondary evidence may not clear a strong name match")
            if r.final_score >= min_score:
                results.append(r)
        results.sort(key=lambda r: (-r.final_score, r.entry_id))
        results = results[: policy.max_matches]
        top = results[0].final_score if results else 0.0
        if top >= policy.strong_threshold:
            outcome = "STRONG_MATCH"
        elif top >= policy.review_threshold:
            outcome = "POTENTIAL_MATCH"
        else:
            outcome = "NO_MATCH"
        return ScreeningDecision(subject.subject_id, policy.client_id, outcome, top,
                                 results, self.list_version, policy.version())
