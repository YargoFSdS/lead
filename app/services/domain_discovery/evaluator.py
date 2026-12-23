"""Avaliador de candidatos: lê, extrai, decide e persiste (spec 03, §6.3, R19–R30)."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum

from app.core.normalize import is_free_email_domain
from app.domain.deps import Deps
from app.domain.enums import DomainLinkKind, DomainLinkStatus
from app.repositories.models import CompanyRow
from app.services.domain_discovery.blocklist import Blocklist
from app.services.domain_discovery.candidates import Candidate


class EvaluationOutcome(StrEnum):
    DECIDED = "DECIDED"
    UNREADABLE = "UNREADABLE"
    DISCARDED = "DISCARDED"
    TRANSIENT = "TRANSIENT"


@dataclass(frozen=True, slots=True)
class EvaluationResult:
    outcome: EvaluationOutcome
    status: DomainLinkStatus | None
    reasons: tuple[str, ...]
    counters: Mapping[str, int]
    retry_after_seconds: float | None = None


class CandidateEvaluator:
    def __init__(
        self,
        deps: Deps,
        *,
        blocklist: Blocklist,
        is_free_email: Callable[[str], bool] = is_free_email_domain,
    ) -> None:
        self._deps = deps
        self._blocklist = blocklist
        self._is_free_email = is_free_email

    async def evaluate(
        self,
        company: CompanyRow,
        candidate: Candidate,
        *,
        host: str | None = None,
        also_kinds: tuple[DomainLinkKind, ...] = (),
    ) -> EvaluationResult:
        raise NotImplementedError("T3: CandidateEvaluator.evaluate")

    async def give_up_transient(self, company: CompanyRow, candidate: Candidate) -> None:
        raise NotImplementedError("T3: CandidateEvaluator.give_up_transient")
