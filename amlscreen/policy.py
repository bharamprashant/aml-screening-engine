"""Per-client screening policy.

Different clients carry different risk: a bank onboarding high-value accounts
wants every plausible hit reviewed, a low-value wallet wants fewer false
positives. The thresholds live in configuration, versioned and logged with
every decision, never hard-coded.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field, asdict
from pathlib import Path


@dataclass(frozen=True)
class ClientPolicy:
    client_id: str
    review_threshold: float = 80.0       # at or above: goes to a human
    strong_threshold: float = 97.0       # at or above: STRONG_MATCH (onboarding paused)
    categories: tuple[str, ...] = ("sanctions", "pep", "ctf")
    dob_mismatch_can_clear: bool = True  # may DOB/nationality evidence drop a strong name match below review?
    max_matches: int = 5
    description: str = ""

    def __post_init__(self):
        if not 0 < self.review_threshold <= self.strong_threshold <= 100:
            raise ValueError(f"{self.client_id}: need 0 < review <= strong <= 100")

    def version(self) -> str:
        blob = json.dumps(asdict(self), sort_keys=True).encode()
        return hashlib.sha256(blob).hexdigest()[:12]


@dataclass
class PolicyBook:
    policies: dict[str, ClientPolicy] = field(default_factory=dict)

    @classmethod
    def load(cls, path: str | Path) -> "PolicyBook":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        book = cls()
        for cid, cfg in data["clients"].items():
            cfg = dict(cfg)
            if "categories" in cfg:
                cfg["categories"] = tuple(cfg["categories"])
            book.policies[cid] = ClientPolicy(client_id=cid, **cfg)
        return book

    def get(self, client_id: str) -> ClientPolicy:
        if client_id not in self.policies:
            raise KeyError(f"no screening policy configured for client '{client_id}'")
        return self.policies[client_id]
