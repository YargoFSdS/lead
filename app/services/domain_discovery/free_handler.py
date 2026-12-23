"""Etapa DOMAIN_FREE (spec 03, R1, R2, R4, R6, R7).

Esta classe nunca lê `deps.search`, `deps.matcher` nem `deps.budget` (R6).
"""

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import PermanentError, RetryableError
from app.core.normalize import is_free_email_domain, normalize_fqdn
from app.domain.constants import JOB_ITEM_MAX_ATTEMPTS
from app.domain.deps import Deps
from app.domain.enums import (
    CompanyDomainState,
    DnsStatus,
    DomainLinkKind,
    DomainLinkStatus,
    DomainSource,
    Eligibility,
    Step,
    StepOutcome,
)
from app.domain.models import StepContext, StepResult
from app.domain.ports import StepHandler
from app.repositories import companies as companies_repo
from app.repositories.models import CompanyRow
from app.services.domain_discovery import queries
from app.services.domain_discovery.blocklist import Blocklist, load_blocklist
from app.services.domain_discovery.candidates import (
    Candidate,
    collect_known,
    inherit_from_root,
    precheck,
    reject_stuck_revoked,
    revoke_lost_inheritance,
    with_revoked,
)
from app.services.domain_discovery.constants import HEURISTIC_TLDS, RULE_VERSION
from app.services.domain_discovery.evaluator import (
    CandidateEvaluator,
    EvaluationOutcome,
    EvaluationResult,
)
from app.services.domain_discovery.heuristic import generate_candidates, generate_labels
from app.services.domain_discovery.step_common import (
    TimeBudget,
    add_counters,
    finish_step,
    next_step_for,
    state_counter,
)
from app.services.domain_discovery.views import LinkView

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class _Run:
    """Estado de uma execução da etapa (T3-40 e T3-41 acrescentam o que precisam)."""

    company: CompanyRow
    attempt: int
    counters: dict[str, int] = field(default_factory=dict)
    # Candidatos de origem forte que devolveram TRANSIENT, com o `retry_after_seconds` da página.
    # T3-40 decide o que fazer com eles (tabela R7); aqui só são anotados.
    transient_strong: list[tuple[Candidate, float | None]] = field(default_factory=list)
    budget: TimeBudget | None = None
    gave_up: bool = False  # R56: orçamento estourou na última tentativa; não inicia mais nada


def build_handler(deps: Deps) -> StepHandler:
    return DomainFreeHandler(deps, blocklist=load_blocklist())


class DomainFreeHandler:
    step: Step = Step.DOMAIN_FREE

    def __init__(
        self,
        deps: Deps,
        *,
        blocklist: Blocklist,
        is_free_email: Callable[[str], bool] = is_free_email_domain,
        heuristic_tlds: tuple[str, ...] = HEURISTIC_TLDS,
    ) -> None:
        self._deps = deps
        self._blocklist = blocklist
        self._is_free_email = is_free_email
        self._heuristic_tlds = heuristic_tlds

    async def handle(self, ctx: StepContext) -> StepResult:
        deps = self._deps
        budget = TimeBudget(deps.clock)  # R56: começa aqui
        now = deps.clock.now()
        async with deps.session_factory() as session:
            company = await companies_repo.get_company(session, ctx.company_id)
        if company is None:
            raise PermanentError("company not found", error_code="COMPANY_NOT_FOUND")
        revoked: list[LinkView] = []
        if company.eligibility is Eligibility.ELIGIBLE:
            # R4: a revogação vem antes do pulo da R1; o que ela revoga é reavaliado agora.
            async with deps.session_factory() as session, session.begin():
                revoked = await revoke_lost_inheritance(
                    session,
                    company,
                    blocklist=self._blocklist,
                    now=now,
                    ttl_days=deps.settings.domain_ttl_days,
                )
        async with deps.session_factory() as session:
            company = await companies_repo.get_company(session, ctx.company_id) or company
            # R4: revogado ainda sem avaliação própria (inclusive pelo paid) nunca é pulado.
            pending = revoked or await queries.pending_revoked_links(session, company.id)
            skip = None if pending else await self._skip_reason(session, company, now)
        if skip is not None:  # R1
            return skip
        run = _Run(company=company, attempt=ctx.attempt, budget=budget)
        known_count = await self._evaluate_known(run, revoked)
        inherited = 0
        if not await self._has_confirmed(company.id):
            inherited = await self._inherit(run, grant=True)  # R2, passo 2
        if not run.gave_up and not await self._has_confirmed(company.id):
            await self._run_heuristic(run)  # R2, passo 3 (T3-40)
        await self._settle_transient(run)  # R7, tabela "Falha temporária"
        async with deps.session_factory() as session, session.begin():
            state = await finish_step(
                session, company.id, Step.DOMAIN_FREE, searched=False, now=deps.clock.now()
            )
        counter = state_counter(state)
        if counter is not None:
            add_counters(run.counters, {counter: 1})
        logger.info(
            "domain.summary",
            extra={
                "company_id": str(company.id),
                "step": Step.DOMAIN_FREE.value,
                "attempt": ctx.attempt,
                "known_candidates": known_count,
                "inherited": inherited,
                "state": state.value,
                "rule_version": RULE_VERSION,
            },
        )
        return StepResult(
            outcome=StepOutcome.DONE,
            next_step=next_step_for(Step.DOMAIN_FREE, state),
            counters=run.counters,
        )

    async def _skip_reason(
        self, session: AsyncSession, company: CompanyRow, now: datetime
    ) -> StepResult | None:
        """R1: `SKIPPED` quando não é elegível ou o estado gravado ainda vale sem sinal novo."""
        if company.eligibility is not Eligibility.ELIGIBLE:
            return StepResult(outcome=StepOutcome.SKIPPED, next_step=None)
        state = company.domain_state
        since = company.domain_state_at
        if state is CompanyDomainState.PENDING or since is None:
            return None
        ttl = timedelta(days=self._deps.settings.domain_ttl_days)
        if since + ttl <= now:
            return None
        if await queries.has_new_signal(session, company.id, since=since):
            return None
        return StepResult(outcome=StepOutcome.SKIPPED, next_step=next_step_for(self.step, state))

    async def _evaluate_known(self, run: _Run, revoked: Sequence[LinkView] = ()) -> int:
        """R2, passo 1: a camada conhecida inteira, pulando o que está decidido (Reavaliação)."""
        deps = self._deps
        company = run.company
        async with deps.session_factory() as session:
            links = await queries.known_links(session, company.id)
            contacts = await queries.registry_contact_email_domains(session, company.id)
            registry = await queries.registry_view(session, company.cnpj)
            pending = await queries.pending_revoked_links(session, company.id)
        seen = {(link.link_id) for link in revoked}
        revoked = [*revoked, *(link for link in pending if link.link_id not in seen)]
        known = with_revoked(
            collect_known(links, contacts, registry, is_free_email=self._is_free_email), revoked
        )
        evaluator = CandidateEvaluator(
            deps, blocklist=self._blocklist, is_free_email=self._is_free_email
        )
        for index, item in enumerate(known):
            candidate = item.candidate
            async with deps.session_factory() as session:
                link = await queries.link_view(session, company.id, candidate.fqdn, candidate.kind)
            verdict = precheck(
                link,
                now=deps.clock.now(),
                rule_version=RULE_VERSION,
                ttl_days=deps.settings.domain_ttl_days,
            )
            if verdict != "EVALUATE":
                continue
            if self._budget_stop(run, candidates_left=len(known) - index):
                break
            result = await evaluator.evaluate(company, candidate, also_kinds=item.also_kinds)
            add_counters(run.counters, result.counters)
            if result.outcome is EvaluationOutcome.TRANSIENT:
                run.transient_strong.append((candidate, result.retry_after_seconds))
            elif result.outcome is not EvaluationOutcome.DECIDED:
                await self._reject_stuck(company.id, candidate.fqdn, revoked, result)
        return len(known)

    async def _reject_stuck(
        self,
        company_id: UUID,
        fqdn: str,
        revoked: Sequence[LinkView],
        result: EvaluationResult,
    ) -> None:
        """R4: revogado sem decisão da avaliação (ilegível, blocklist) não pode ficar travado."""
        mine = [link for link in revoked if link.fqdn == fqdn]
        if not mine:
            return
        category = self._blocklist.category_of(fqdn)
        if category is not None:
            reason = f"BLOCKLISTED:{category.value}"
        elif result.reasons:
            reason = result.reasons[0]
        elif any(link.domain_is_shared for link in mine):
            reason = "DOMAIN_SHARED"
        else:
            reason = "NO_READABLE_PAGE"
        async with self._deps.session_factory() as session, session.begin():
            await reject_stuck_revoked(
                session, company_id, mine, reason=reason, now=self._deps.clock.now()
            )

    async def _has_confirmed(self, company_id: UUID) -> bool:
        async with self._deps.session_factory() as session:
            confirmed, _ = await queries.link_status_summary(session, company_id)
        return confirmed

    async def _inherit(self, run: _Run, *, grant: bool) -> int:
        deps = self._deps
        async with deps.session_factory() as session, session.begin():
            inherited = await inherit_from_root(
                session,
                run.company,
                blocklist=self._blocklist,
                now=deps.clock.now(),
                ttl_days=deps.settings.domain_ttl_days,
                grant=grant,
            )
        add_counters(run.counters, {"domain.confirmed.group": inherited})
        return inherited

    async def _settle_transient(self, run: _Run) -> None:
        """R7 (D3-2): origem forte com falha temporária, depois de avaliados todos os candidatos."""
        if not run.transient_strong:
            return
        confirmed, review = await self._summary(run.company.id)
        if confirmed or review:
            return
        if run.attempt < JOB_ITEM_MAX_ATTEMPTS:
            delays = [after for _, after in run.transient_strong if after is not None]
            raise RetryableError(
                "",
                error_code="DOMAIN_TRANSIENT",
                retry_after_seconds=max(delays) if delays else None,
            )
        evaluator = CandidateEvaluator(
            self._deps, blocklist=self._blocklist, is_free_email=self._is_free_email
        )
        for candidate, _ in run.transient_strong:
            await evaluator.give_up_transient(run.company, candidate)

    async def _summary(self, company_id: UUID) -> tuple[bool, bool]:
        async with self._deps.session_factory() as session:
            return await queries.link_status_summary(session, company_id)

    async def _heuristic_candidates(self, company: CompanyRow) -> list[str]:
        """R10: gera, filtra (blocklist, gratuito, compartilhado) e só então corta no limite."""
        deps = self._deps
        legal = company.legal_name or ""
        labels = generate_labels(company.trade_name, legal)
        generated = generate_candidates(
            company.trade_name,
            legal,
            tlds=self._heuristic_tlds,
            limit=max(len(labels), 1) * len(self._heuristic_tlds),
        )
        kept = [
            fqdn
            for fqdn in generated
            if self._blocklist.category_of(fqdn) is None and not self._is_free_email(fqdn)
        ]
        async with deps.session_factory() as session:
            shared = await queries.shared_among(session, kept) if kept else set()
        kept = [fqdn for fqdn in kept if fqdn not in shared]
        return kept[: deps.settings.max_heuristic_candidates]

    async def _run_heuristic(self, run: _Run) -> None:
        """R2, passo 3 (R10, R11): DNS por candidato e a mesma avaliação dos demais."""
        deps = self._deps
        company = run.company
        evaluator = CandidateEvaluator(
            deps, blocklist=self._blocklist, is_free_email=self._is_free_email
        )
        candidates = await self._heuristic_candidates(company)
        for index, fqdn in enumerate(candidates):
            async with deps.session_factory() as session:
                link = await queries.link_view(session, company.id, fqdn, DomainLinkKind.WEBSITE)
            verdict = precheck(
                link,
                now=deps.clock.now(),
                rule_version=RULE_VERSION,
                ttl_days=deps.settings.domain_ttl_days,
            )
            if verdict != "EVALUATE":  # R2, Reavaliação: decidido e fresco, sem DNS
                continue
            if self._budget_stop(run, candidates_left=len(candidates) - index):
                return
            host, dns_status = await self._resolve(fqdn)
            if host is None:
                if dns_status is DnsStatus.TEMPORARY_ERROR:
                    self._log_transient(company.id, fqdn, dns_status=dns_status.value)
                else:
                    add_counters(run.counters, {"domain.heuristic_dns_miss": 1})
                continue
            if normalize_fqdn(fqdn) is None:  # sem sufixo público: nunca vira `domains`
                continue
            candidate = Candidate(fqdn, DomainSource.HEURISTIC, DomainLinkKind.WEBSITE)
            result = await evaluator.evaluate(company, candidate, host=host)
            add_counters(run.counters, result.counters)
            if result.outcome is EvaluationOutcome.TRANSIENT:
                self._log_transient(company.id, fqdn, fetch_status="TRANSIENT")
            elif result.status is DomainLinkStatus.CONFIRMED:
                return

    def _budget_stop(self, run: _Run, *, candidates_left: int) -> bool:
        """R56: antes de iniciar um candidato. Tentativas 1 e 2 levantam; a última loga e para."""
        if run.budget is None or not run.budget.exceeded():
            return False
        if run.attempt < JOB_ITEM_MAX_ATTEMPTS:
            raise RetryableError("", error_code="DOMAIN_TIME_BUDGET")
        run.gave_up = True
        logger.info(
            "domain.time_budget_gave_up",
            extra={
                "company_id": str(run.company.id),
                "step": Step.DOMAIN_FREE.value,
                "attempt": run.attempt,
                "candidates_left": candidates_left,
            },
        )
        return True

    async def _resolve(self, fqdn: str) -> tuple[str | None, DnsStatus]:
        """R11: `fqdn`, depois `www.<fqdn>`. Devolve o host que resolve (ou `None`) e o status."""
        first = await self._deps.dns.resolve_host(fqdn)
        if first.status is DnsStatus.RESOLVES:
            return fqdn, first.status
        second = await self._deps.dns.resolve_host("www." + fqdn)
        if second.status is DnsStatus.RESOLVES:
            return "www." + fqdn, second.status
        temporary = DnsStatus.TEMPORARY_ERROR in (first.status, second.status)
        return None, DnsStatus.TEMPORARY_ERROR if temporary else second.status

    @staticmethod
    def _log_transient(
        company_id: UUID,
        fqdn: str,
        *,
        dns_status: str | None = None,
        fetch_status: str | None = None,
    ) -> None:
        logger.info(
            "domain.candidate_transient",
            extra={
                "company_id": str(company_id),
                "domain": fqdn,
                "source": DomainSource.HEURISTIC.value,
                "dns_status": dns_status,
                "fetch_status": fetch_status,
            },
        )
