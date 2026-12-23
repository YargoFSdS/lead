"""Etapa DOMAIN_PAID (spec 03, R31, R32, R37, R4, R7).

Os passos 4 e 6 (matcher, R40, R56) ficam em `_run_matcher`.
"""

import logging
from collections.abc import Callable
from datetime import datetime, timedelta

from app.core.errors import PermanentError, RetryableError
from app.core.normalize import is_free_email_domain
from app.domain.constants import JOB_ITEM_MAX_ATTEMPTS
from app.domain.deps import Deps
from app.domain.enums import CompanyDomainState, Eligibility, Step, StepOutcome
from app.domain.models import StepContext, StepResult
from app.domain.ports import StepHandler
from app.repositories import companies as companies_repo
from app.repositories.models import CompanyRow
from app.services.company_matching.service import MatchingService
from app.services.domain_discovery import queries
from app.services.domain_discovery.blocklist import Blocklist, load_blocklist
from app.services.domain_discovery.candidates import inherit_from_root, revoke_lost_inheritance
from app.services.domain_discovery.constants import RULE_VERSION
from app.services.domain_discovery.evaluator import CandidateEvaluator
from app.services.domain_discovery.search_flow import run_search
from app.services.domain_discovery.step_common import (
    TimeBudget,
    add_counters,
    finish_step,
    next_step_for,
    state_counter,
)

logger = logging.getLogger(__name__)


def build_handler(deps: Deps) -> StepHandler:
    return DomainPaidHandler(deps, blocklist=load_blocklist())


class DomainPaidHandler:
    step: Step = Step.DOMAIN_PAID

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

    async def handle(self, ctx: StepContext) -> StepResult:
        deps = self._deps
        budget = TimeBudget(deps.clock)  # R56: começa aqui
        async with deps.session_factory() as session:
            company = await companies_repo.get_company(session, ctx.company_id)
        if company is None:
            raise PermanentError("company not found", error_code="COMPANY_NOT_FOUND")
        if company.eligibility is Eligibility.ELIGIBLE:
            # R4: revoga a herança sem origem antes das pré-condições (o estado é recalculado).
            async with deps.session_factory() as session, session.begin():
                revoked = await revoke_lost_inheritance(
                    session,
                    company,
                    blocklist=self._blocklist,
                    now=deps.clock.now(),
                    ttl_days=deps.settings.domain_ttl_days,
                )
            if revoked:
                async with deps.session_factory() as session:
                    company = await companies_repo.get_company(session, ctx.company_id) or company
        skip = self._precondition_skip(ctx, company)  # R31, passos 1 e 2
        if skip is not None:
            return skip
        counters: dict[str, int] = {}
        inherited = await self._inherit(company, counters)  # R31, passo 3
        acted = inherited > 0
        searched = False
        if not acted:
            if ctx.options.llm_enabled:
                acted = await self._run_matcher(ctx, company, budget, counters) or acted  # passo 4
            if ctx.options.search_enabled and await self._may_search(company):
                outcome = await run_search(
                    deps,
                    ctx,
                    company,
                    evaluator=CandidateEvaluator(
                        deps, blocklist=self._blocklist, is_free_email=self._is_free_email
                    ),
                    blocklist=self._blocklist,
                    is_free_email=self._is_free_email,
                    budget=budget,
                )
                add_counters(counters, outcome.counters)
                searched = outcome.searched
                acted = True
                # R31, passo 6: matcher sobre os candidatos da busca (sem repetir o corte).
                if ctx.options.llm_enabled and not outcome.stopped_by_time:
                    await self._run_matcher(ctx, company, budget, counters, searched=searched)
        if not acted:
            return StepResult(
                outcome=StepOutcome.SKIPPED,
                next_step=next_step_for(self.step, company.domain_state),
            )
        async with deps.session_factory() as session, session.begin():
            state = await finish_step(
                session, company.id, Step.DOMAIN_PAID, searched=searched, now=deps.clock.now()
            )
        counter = state_counter(state)
        if counter is not None:
            add_counters(counters, {counter: 1})
        logger.info(
            "domain.summary",
            extra={
                "company_id": str(company.id),
                "step": Step.DOMAIN_PAID.value,
                "attempt": ctx.attempt,
                "inherited": inherited,
                "searched": searched,
                "state": state.value,
                "rule_version": RULE_VERSION,
            },
        )
        return StepResult(
            outcome=StepOutcome.DONE,
            next_step=next_step_for(self.step, state),
            counters=counters,
        )

    @staticmethod
    def _precondition_skip(ctx: StepContext, company: CompanyRow) -> StepResult | None:
        if company.eligibility is not Eligibility.ELIGIBLE:
            return StepResult(outcome=StepOutcome.SKIPPED, next_step=None)
        if company.domain_state is CompanyDomainState.CONFIRMED:
            return StepResult(outcome=StepOutcome.SKIPPED, next_step=Step.CONTACTS)
        if not ctx.options.search_enabled and not ctx.options.llm_enabled:
            return StepResult(
                outcome=StepOutcome.SKIPPED,
                next_step=next_step_for(Step.DOMAIN_PAID, company.domain_state),
            )
        return None

    async def _inherit(self, company: CompanyRow, counters: dict[str, int]) -> int:
        deps = self._deps
        async with deps.session_factory() as session, session.begin():
            inherited = await inherit_from_root(
                session,
                company,
                blocklist=self._blocklist,
                now=deps.clock.now(),
                ttl_days=deps.settings.domain_ttl_days,
            )
        add_counters(counters, {"domain.confirmed.group": inherited})
        return inherited

    async def _may_search(self, company: CompanyRow) -> bool:
        """R32: sem vínculo CONFIRMED/REVIEW_REQUIRED e fora do prazo de `search_retry_days`."""
        async with self._deps.session_factory() as session:
            confirmed, review = await queries.link_status_summary(session, company.id)
        if confirmed or review:
            return False
        return self._retry_due(company.last_search_at, self._deps.clock.now())

    def _retry_due(self, last: datetime | None, now: datetime) -> bool:
        if last is None:
            return True
        return last + timedelta(days=self._deps.settings.search_retry_days) <= now

    async def _run_matcher(
        self,
        ctx: StepContext,
        company: CompanyRow,
        budget: TimeBudget,
        counters: dict[str, int],
        *,
        searched: bool = False,
    ) -> bool:
        """R31, passos 4 e 6 (R40, R56). `searched`: alguma busca já devolveu resultado."""
        if budget.exceeded():
            if ctx.attempt < JOB_ITEM_MAX_ATTEMPTS and not searched:
                raise RetryableError("", error_code="DOMAIN_TIME_BUDGET")
            logger.info(
                "domain.time_budget_gave_up",
                extra={
                    "company_id": str(company.id),
                    "step": ctx.step.value,
                    "attempt": ctx.attempt,
                    "candidates_left": 0,
                },
            )
            return False
        service = MatchingService(self._deps, blocklist=self._blocklist)
        result = await service.run(ctx, company)
        add_counters(counters, result)
        return result.get("matcher.requests", 0) > 0
