"""Esquema da saída estruturada do matcher (spec 03, R44)."""

from typing import Literal

from pydantic import BaseModel, ConfigDict


class MatcherItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    candidate_id: str
    decision: Literal["CONFIRMED", "REVIEW_REQUIRED", "REJECTED"]
    confidence: float
    evidence_ids: list[str]
    reasons: list[str]
    conflicts: list[str]


class MatcherOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    results: list[MatcherItem]
