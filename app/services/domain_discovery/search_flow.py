"""Fluxo da busca paga (spec 03, R32–R37, R39)."""

from collections.abc import Callable, Mapping, Sequence, Set
from dataclasses import dataclass

from app.domain.deps import Deps
from app.domain.models import SearchResult, StepContext
from app.repositories.models import CompanyRow
from app.services.domain_discovery.blocklist import Blocklist
from app.services.domain_discovery.evaluator import CandidateEvaluator
from app.services.domain_discovery.step_common import TimeBudget


def build_queries(company: CompanyRow, *, max_queries: int) -> list[str]:
    raise NotImplementedError("T3: build_queries")


def filter_results(
    results: Sequence[SearchResult],
    *,
    blocklist: Blocklist,
    is_free_email: Callable[[str], bool],
    shared: Set[str],
    rejected: Set[str],
    limit: int,
) -> list[str]:
    raise NotImplementedError("T3: filter_results")


@dataclass(frozen=True, slots=True)
class SearchOutcome:
    searched: bool
    counters: Mapping[str, int]
    stopped_by_time: bool


async def run_search(
    deps: Deps,
    ctx: StepContext,
    company: CompanyRow,
    *,
    evaluator: CandidateEvaluator,
    blocklist: Blocklist,
    is_free_email: Callable[[str], bool],
    budget: TimeBudget,
) -> SearchOutcome:
    raise NotImplementedError("T3: run_search")
