"""Etapa CONTACTS (stub da Fase 0; T4 substitui). Spec 00, §5.9.

`ContactsStepHandler` é o handler real da T4 (esqueleto na T4-19; corpo nas T4-39 a T4-41).
`build_handler` continua devolvendo o stub até a T4-42.
"""

import logging
from datetime import timedelta
from typing import Final

from app.core.errors import RetryableError
from app.domain.constants import JOB_ITEM_MAX_ATTEMPTS
from app.domain.deps import Deps
from app.domain.enums import Step, StepOutcome
from app.domain.models import StepContext, StepResult
from app.domain.ports import StepHandler
from app.repositories import domains as domains_repo
from app.services._stub import PassThroughHandler
from app.services.crawling import queries
from app.services.crawling.crawler import CrawlResult, CrawlStatus, DomainCrawler

logger = logging.getLogger(__name__)

MAX_DOMAINS_PER_COMPANY: Final = 3  # spec 04 §4, R34
CRAWL_TEMPORARY_FAILURE: Final = "CRAWL_TEMPORARY_FAILURE"

# CrawlResult.counters -> catálogo de contadores do job (R35)
_CRAWL_COUNTER_KEYS: Final = (
    ("pages_fetched", "crawl.pages"),
    ("pages_robots_blocked", "crawl.robots_blocked"),
    ("pages_failed", "crawl.fetch_errors"),
)


def build_handler(deps: Deps) -> StepHandler:
    return PassThroughHandler(Step.CONTACTS)


class ContactsStepHandler:
    step: Step = Step.CONTACTS

    def __init__(self, deps: Deps) -> None:
        self._deps = deps
        self._crawler = DomainCrawler(fetcher=deps.fetcher, settings=deps.settings)

    async def handle(self, ctx: StepContext) -> StepResult:
        deps = self._deps
        async with deps.session_factory() as session, session.begin():
            eligible = await queries.eligible_domains(
                session, ctx.company_id, limit=MAX_DOMAINS_PER_COMPANY
            )
        if eligible.confirmed == 0:
            return self._skipped(ctx, "NO_CONFIRMED_DOMAIN")
        if not eligible.targets:
            return self._skipped(ctx, "SHARED_DOMAIN")

        counters: dict[str, int] = {}
        failures: list[queries.DomainTarget] = []
        retry_after: list[float] = []
        crawled = 0
        for target in eligible.targets:
            result = await self._crawl_one(target)
            if result is None:  # fresco na releitura
                continue
            if result.status is CrawlStatus.TEMPORARY_FAILURE:
                failures.append(target)
                if result.retry_after_seconds is not None:
                    retry_after.append(result.retry_after_seconds)
                continue
            crawled += 1
            _add(counters, "crawl.domains", 1)
            _add(counters, "crawl.needs_js", int(result.needs_js))
            for origem, chave in _CRAWL_COUNTER_KEYS:
                _add(counters, chave, result.counters.get(origem, 0))

        if failures:
            maior = max(retry_after) if retry_after else None
            if ctx.attempt < JOB_ITEM_MAX_ATTEMPTS:
                raise RetryableError(
                    "", error_code=CRAWL_TEMPORARY_FAILURE, retry_after_seconds=maior
                )
            for target in failures:
                logger.warning(
                    "crawl.gave_up",
                    extra={
                        "job_id": str(ctx.job_id),
                        "company_id": str(ctx.company_id),
                        "domain_id": str(target.domain_id),
                        "attempt": ctx.attempt,
                        "retry_after_seconds": maior,
                    },
                )
        elif crawled == 0:
            return self._skipped(ctx, "DOMAIN_FRESH")
        return StepResult(outcome=StepOutcome.DONE, next_step=Step.VALIDATE_FREE, counters=counters)

    async def _crawl_one(self, target: queries.DomainTarget) -> CrawlResult | None:
        """R30: exclusão, releitura, crawl sem transação e gravação final (`None` = fresco)."""
        deps = self._deps
        async with deps.rate_limits.exclusive(f"crawl:{target.domain_id}"):
            async with deps.session_factory() as session, session.begin():
                crawled_at = await queries.get_crawled_at(session, target.domain_id)
            ttl = timedelta(days=deps.settings.domain_ttl_days)
            if crawled_at is not None and crawled_at + ttl > deps.clock.now():
                return None
            result = await self._crawler.crawl(target.fqdn)
            if result.status is CrawlStatus.TEMPORARY_FAILURE:
                return result
            now = deps.clock.now()
            async with deps.session_factory() as session, session.begin():
                if result.needs_js:
                    await domains_repo.mark_needs_js(session, target.domain_id)
                await domains_repo.mark_crawled(session, target.domain_id, now=now)
            return result

    def _skipped(self, ctx: StepContext, reason: str) -> StepResult:
        logger.info(
            "crawl.skipped",
            extra={
                "job_id": str(ctx.job_id),
                "company_id": str(ctx.company_id),
                "reason": reason,
            },
        )
        return StepResult(outcome=StepOutcome.SKIPPED, next_step=Step.VALIDATE_FREE)


def _add(counters: dict[str, int], key: str, value: int) -> None:
    if value:
        counters[key] = counters.get(key, 0) + value
