"""Fluxo da busca paga (spec 03, R32–R37, R39, R56)."""

import logging
import re
import unicodedata
from collections.abc import Callable, Mapping, Sequence, Set
from dataclasses import dataclass
from urllib.parse import urlsplit
from uuid import UUID

from app.core.errors import ProviderRateLimitedError, RetryableError
from app.core.normalize import format_cnpj, registrable_domain, strip_cpf
from app.domain.constants import JOB_ITEM_MAX_ATTEMPTS, OPERATION_SEARCH
from app.domain.deps import Deps
from app.domain.enums import DomainLinkKind, DomainLinkStatus, DomainSource
from app.domain.models import SearchResult, StepContext
from app.repositories import companies as companies_repo
from app.repositories.models import CompanyRow
from app.services.domain_discovery import queries
from app.services.domain_discovery.blocklist import Blocklist
from app.services.domain_discovery.candidates import Candidate
from app.services.domain_discovery.constants import SEARCH_MAX_CANDIDATES, SEARCH_RESULT_LIMIT
from app.services.domain_discovery.evaluator import CandidateEvaluator, EvaluationOutcome
from app.services.domain_discovery.heuristic import LEGAL_SUFFIXES
from app.services.domain_discovery.name_similarity import redact_contacts
from app.services.domain_discovery.step_common import TimeBudget, add_counters

logger = logging.getLogger(__name__)

_WORD = re.compile(r"[^\W_]+")
_MARKER = re.compile(r"\[(?:email|telefone|documento)\]")
_SUFFIXES: tuple[tuple[str, ...], ...] = tuple(
    sorted((tuple(s.split()) for s in LEGAL_SUFFIXES), key=len, reverse=True)
)


def _fold(word: str) -> str:
    decomposed = unicodedata.normalize("NFKD", word)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower()


def _search_name(raw: str | None) -> str:
    """R33: sem CPF, e-mail e telefone (removidos, não mascarados) nem sufixos do fim.

    Acentos e maiúsculas preservados.
    """
    if not raw:
        return ""
    text = strip_cpf(_MARKER.sub(" ", redact_contacts(raw)))
    matches = list(_WORD.finditer(text))
    tokens = [_fold(m.group()) for m in matches]
    end = len(tokens)
    removed = True
    while removed and end:
        removed = False
        for parts in _SUFFIXES:
            if end >= len(parts) and tuple(tokens[end - len(parts) : end]) == parts:
                end -= len(parts)
                removed = True
                break
    if end == 0:
        return ""
    return " ".join(text[: matches[end - 1].end()].split())


def build_queries(company: CompanyRow, *, max_queries: int) -> list[str]:
    """R33: até `max_queries` consultas, a segunda só serve a quem a primeira não resolveu."""
    legal = _search_name(company.legal_name)
    name = _search_name(company.trade_name) or legal
    if max_queries < 1 or not name:
        return []
    first = " ".join(part for part in (name, company.city, company.state) if part)
    result = [" ".join(first.split())]
    if max_queries >= 2 and legal:
        result.append(f'"{legal}" CNPJ {format_cnpj(company.cnpj)}')
    return result[:max_queries]


def _domain_of(result: SearchResult) -> str | None:
    """R35/R36: só o host do resultado é usado; o resto do objeto nunca sai daqui."""
    try:
        host = urlsplit(result.url).hostname
    except ValueError:
        return None
    return registrable_domain(host) if host else None


def result_domains(results: Sequence[SearchResult]) -> list[str]:
    return [d for d in (_domain_of(r) for r in results) if d is not None]


def filter_results(
    results: Sequence[SearchResult],
    *,
    blocklist: Blocklist,
    is_free_email: Callable[[str], bool],
    shared: Set[str],
    rejected: Set[str],
    limit: int,
) -> list[str]:
    """R36: domínios registráveis, na ordem recebida, sem descartados nem repetições."""
    kept: list[str] = []
    for domain in result_domains(results):
        if len(kept) >= limit:
            break
        if (
            domain in kept
            or blocklist.category_of(domain) is not None
            or is_free_email(domain)
            or domain in shared
            or domain in rejected
        ):
            continue
        kept.append(domain)
    return kept


@dataclass(frozen=True, slots=True)
class SearchOutcome:
    searched: bool
    counters: Mapping[str, int]
    stopped_by_time: bool


async def _call_search(deps: Deps, ctx: StepContext, query: str) -> list[SearchResult]:
    """R34: a chamada paga, na forma única da seção 4, sem transação aberta."""
    try:
        async with (
            deps.budget.charge(
                job_id=ctx.job_id, provider=deps.search.name, operation=OPERATION_SEARCH, units=1
            ),
            deps.rate_limits.provider(deps.search.name),
        ):
            return await deps.search.search(query, limit=SEARCH_RESULT_LIMIT)
    except ProviderRateLimitedError as exc:
        if exc.retry_after_seconds is not None:
            deps.rate_limits.defer_provider(deps.search.name, exc.retry_after_seconds)
        raise


async def _candidates_of(
    deps: Deps,
    company: CompanyRow,
    results: Sequence[SearchResult],
    *,
    blocklist: Blocklist,
    is_free_email: Callable[[str], bool],
) -> list[str]:
    domains = result_domains(results)
    async with deps.session_factory() as session:
        shared = await queries.shared_among(session, domains)
        rejected = await queries.rejected_fqdns(session, company.id)
    return filter_results(
        results,
        blocklist=blocklist,
        is_free_email=is_free_email,
        shared=shared,
        rejected=rejected,
        limit=SEARCH_MAX_CANDIDATES,
    )


def _stop_for_time(
    ctx: StepContext,
    company_id: UUID,
    *,
    answered: bool,
    counters: Mapping[str, int],
    candidates_left: int,
) -> SearchOutcome:
    """R56: antes de uma busca respondida e com tentativas sobrando, tenta de novo."""
    if ctx.attempt < JOB_ITEM_MAX_ATTEMPTS and not answered:
        raise RetryableError("", error_code="DOMAIN_TIME_BUDGET")
    logger.info(
        "domain.time_budget_gave_up",
        extra={
            "company_id": str(company_id),
            "step": ctx.step.value,
            "attempt": ctx.attempt,
            "candidates_left": candidates_left,
        },
    )
    return SearchOutcome(searched=answered, counters=dict(counters), stopped_by_time=True)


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
    """R32–R37: consulta, filtra e avalia até o primeiro CONFIRMED.

    Só grava `last_search_at`, logo após a primeira busca respondida.
    """
    counters: dict[str, int] = {}
    answered = False
    plan = build_queries(company, max_queries=deps.settings.max_searches_per_company)
    for query in plan:
        if budget.exceeded():
            return _stop_for_time(
                ctx, company.id, answered=answered, counters=counters, candidates_left=0
            )
        add_counters(counters, {"search.requests": 1})
        results = await _call_search(deps, ctx, query)
        answered = True
        # R37/R56: a busca paga já foi liquidada; lembra dela antes de qualquer outra falha.
        async with deps.session_factory() as session, session.begin():
            await companies_repo.mark_searched(session, company.id, now=deps.clock.now())
        candidates = await _candidates_of(
            deps, company, results, blocklist=blocklist, is_free_email=is_free_email
        )
        logger.info(
            "search.results",
            extra={
                "company_id": str(company.id),
                "results": len(results),
                "candidates": len(candidates),
            },
        )
        if not candidates:
            continue
        for index, fqdn in enumerate(candidates):
            if budget.exceeded():
                return _stop_for_time(
                    ctx,
                    company.id,
                    answered=answered,
                    counters=counters,
                    candidates_left=len(candidates) - index,
                )
            outcome = await evaluator.evaluate(
                company,
                Candidate(fqdn=fqdn, source=DomainSource.SEARCH, kind=DomainLinkKind.WEBSITE),
            )
            add_counters(counters, outcome.counters)
            if outcome.outcome is EvaluationOutcome.TRANSIENT:
                logger.info(
                    "domain.candidate_transient",
                    extra={"company_id": str(company.id), "domain": fqdn, "source": "SEARCH"},
                )
            elif outcome.status is DomainLinkStatus.CONFIRMED:
                break
        break
    return SearchOutcome(searched=answered, counters=counters, stopped_by_time=False)
