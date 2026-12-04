"""Tenant screening policy: which authorities apply, thresholds, freshness, dual control.

Never apply every sanctions regime to everyone: a Swedish bank's legal nexus decides
which authorities are *required*. Policies are versioned; every result records the
version it used so it can be replayed.
"""

from __future__ import annotations

import hashlib
import json

from pydantic import BaseModel, Field


class SourceRequirement(BaseModel):
    authority: str
    max_age_hours: int = 48       # freshness policy (assumption, set per tenant)


class TenantPolicy(BaseModel):
    tenant_id: str
    description: str = ""
    required_sources: list[SourceRequirement]
    retrieval_threshold: float = 75.0       # name similarity needed to become a candidate
    strong_name_threshold: float = 90.0
    auto_discount_on_contradiction: bool = False  # may verified contradicting evidence close an alert as FALSE_POSITIVE?
    dual_control_on_strong: bool = True     # STRONG candidates need two different reviewers
    suppression_days: int = 365
    categories: list[str] = Field(default_factory=lambda: ["sanctions", "pep"])

    def version(self) -> str:
        return hashlib.sha256(json.dumps(self.model_dump(), sort_keys=True).encode()).hexdigest()[:12]

    def authorities(self) -> list[str]:
        return [s.authority for s in self.required_sources]
