"""Etapa CONTACTS (T4). Spec 00, §5.9.

`ContactsStepHandler` é o handler real da T4 (esqueleto na T4-19; corpo nas T4-39 a T4-41).
`build_handler` devolve o handler real (T4-42).
"""

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import RetryableError
from app.domain.constants import JOB_ITEM_MAX_ATTEMPTS
from app.domain.deps import Deps
from app.domain.enums import (
    ContactOrigin,
    ContactType,
    Department,
    EvidenceKind,
    Step,
    StepOutcome,
)
from app.domain.models import ContactClassification, StepContext, StepResult
from app.domain.ports import StepHandler
from app.providers.http.html_worker import isolation_budget, run_isolated
from app.repositories import contacts as contacts_repo
from app.repositories import domains as domains_repo
from app.repositories import evidence as evidence_repo
from app.repositories.types import ContactUpsert, EvidenceCreate
from app.services.contact_extraction import SiteContact, extract_contacts
from app.services.contact_extraction.extractor import (
    MAX_CONTACTS_PER_TYPE,
    ExtractionResult,
    skipped_result,
)
from app.services.crawling import queries
from app.services.crawling.crawler import CrawlResult, CrawlStatus, DomainCrawler
from app.services.crawling.merge import merge_contacts

logger = logging.getLogger(__name__)

MAX_DOMAINS_PER_COMPANY: Final = 3  # spec 04 §4, R34
CRAWL_TEMPORARY_FAILURE: Final = "CRAWL_TEMPORARY_FAILURE"
CLASSIFIER_ERROR_RULE: Final = "t4/classifier-error"
_FORBIDDEN_CHARS: Final = str.maketrans("", "", "\x00\x1f")  # ADR-0007: o repositório recusa

# CrawlResult.counters -> catálogo de contadores do job (R35)
_CRAWL_COUNTER_KEYS: Final = (
    ("pages_fetched", "crawl.pages"),
    ("pages_robots_blocked", "crawl.robots_blocked"),
    ("pages_failed", "crawl.fetch_errors"),
)


def build_handler(deps: Deps) -> StepHandler:
    return ContactsStepHandler(deps)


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
        done_count = 0
        total = len(eligible.targets)
        started = deps.clock.monotonic()
        for index, target in enumerate(eligible.targets, start=1):
            domain_started = deps.clock.monotonic()
            try:
                done = await self._crawl_one(target)
            except asyncio.CancelledError:
                self._log_interrupted(ctx, target, done_count, total, started)
                raise
            if done is None:  # fresco na releitura
                done_count += 1
                continue
            result, contact_counters, extras = done
            self._log_summary(
                ctx,
                target,
                result,
                extras,
                index=index,
                total=total,
                elapsed=deps.clock.monotonic() - domain_started,
            )
            for chave, valor in contact_counters.items():
                _add(counters, chave, valor)
            if result.status is CrawlStatus.TEMPORARY_FAILURE:
                failures.append(target)
                if result.retry_after_seconds is not None:
                    retry_after.append(result.retry_after_seconds)
                continue
            done_count += 1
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

    async def _crawl_one(
        self, target: queries.DomainTarget
    ) -> tuple[CrawlResult, dict[str, int], dict[str, int]] | None:
        """R30: exclusão, releitura, crawl sem transação e gravação final (`None` = fresco)."""
        deps = self._deps
        async with deps.rate_limits.exclusive(f"crawl:{target.domain_id}"):
            async with deps.session_factory() as session, session.begin():
                crawled_at = await queries.get_crawled_at(session, target.domain_id)
            ttl = timedelta(days=deps.settings.domain_ttl_days)
            if crawled_at is not None and crawled_at + ttl > deps.clock.now():
                return None
            # R29: disjuntor por domínio; o crawl e a extração do domínio dividem o orçamento de
            # tempo isolado (depois do primeiro estouro as demais páginas viram skipped_oversized).
            with isolation_budget():
                result = await self._crawler.crawl(target.fqdn)
                if result.status is CrawlStatus.TEMPORARY_FAILURE:
                    return result, {}, {}
                extractions = await self._extract_pages(result, target)
            # R33: juntar -> teto -> supressão -> classificação, tudo fora de transação.
            merged = merge_contacts(
                [e.contacts for e in extractions], cap_per_type=MAX_CONTACTS_PER_TYPE
            )
            extras = {
                "technical_discarded": sum(
                    e.counters.get("technical_emails_skipped", 0) for e in extractions
                ),
                "contacts_truncated": merged.truncated
                + sum(e.counters.get("contacts_truncated", 0) for e in extractions),
                "obfuscated_skipped": sum(
                    e.counters.get("obfuscated_skipped", 0) for e in extractions
                ),
                "extract_errors": sum(e.counters.get("extract_errors", 0) for e in extractions),
                "skipped_oversized": sum(
                    e.counters.get("skipped_oversized", 0) for e in extractions
                ),
            }
            counters: dict[str, int] = {}
            ready: list[tuple[SiteContact, ContactClassification]] = []
            for item in merged.contacts:
                contact = item.contact
                if await deps.suppression.is_suppressed(contact.type, contact.normalized_value):
                    _add(counters, "contacts.suppressed", 1)
                    continue
                ready.append((item, self._classify(item, target)))
            now = deps.clock.now()
            async with deps.session_factory() as session, session.begin():
                known = await queries.site_contact_keys(session, target.domain_id)
                extras["contacts_new"] = sum(
                    (i.contact.type, i.contact.normalized_value) not in known for i, _ in ready
                )
                for item, verdict in ready:
                    await self._save(session, target, item, verdict, known, now, counters)
                if result.needs_js:
                    await domains_repo.mark_needs_js(session, target.domain_id)
                await domains_repo.mark_crawled(session, target.domain_id, now=now)
            return result, counters, extras

    async def _extract_pages(
        self, result: CrawlResult, target: queries.DomainTarget
    ) -> list[ExtractionResult]:
        """R29: CPU pura sobre HTML de terceiros, num processo filho com limite de memória e de
        tempo. Estouro vira página vazia contada em skipped_oversized."""
        return [
            await run_isolated(
                extract_contacts,
                p.html,
                default=skipped_result(),
                page_url=p.url,
                page_kind=p.kind,
                site_fqdn=target.fqdn,
                captured_at=p.fetched_at,
            )
            for p in result.pages
        ]

    def _log_summary(
        self,
        ctx: StepContext,
        target: queries.DomainTarget,
        result: CrawlResult,
        extras: dict[str, int],
        *,
        index: int,
        total: int,
        elapsed: float,
    ) -> None:
        """R35: só inteiros, ids e o status; nunca URL, caminho, trecho ou contato."""
        logger.info(
            "crawl.summary",
            extra={
                "job_id": str(ctx.job_id),
                "company_id": str(ctx.company_id),
                "domain_id": str(target.domain_id),
                "crawl_status": result.status.value,
                "home_unavailable": int(result.status is CrawlStatus.HOME_UNAVAILABLE),
                "pages_offsite_discarded": result.counters.get("pages_offsite_discarded", 0),
                "contacts_new": extras.get("contacts_new", 0),
                "technical_discarded": extras.get("technical_discarded", 0),
                "contacts_truncated": extras.get("contacts_truncated", 0),
                "obfuscated_skipped": extras.get("obfuscated_skipped", 0),
                "extract_errors": extras.get("extract_errors", 0),
                "skipped_oversized": extras.get("skipped_oversized", 0),
                "elapsed_ms": round(elapsed * 1000),
                "domain_index": index,
                "domains_eligible": total,
            },
        )

    def _log_interrupted(
        self,
        ctx: StepContext,
        target: queries.DomainTarget,
        done: int,
        total: int,
        started: float,
    ) -> None:
        """R34 (V13): o corte do worker chega como cancelamento; nada é gravado aqui."""
        logger.warning(
            "crawl.interrupted",
            extra={
                "job_id": str(ctx.job_id),
                "company_id": str(ctx.company_id),
                "domain_id": str(target.domain_id),
                "domains_done": done,
                "domains_eligible": total,
                "elapsed_ms": round((self._deps.clock.monotonic() - started) * 1000),
            },
        )

    def _classify(self, item: SiteContact, target: queries.DomainTarget) -> ContactClassification:
        """R32: exceção do classificador vira UNKNOWN; o log não leva o valor."""
        try:
            return self._deps.classifier.classify(item.contact)
        except Exception as exc:
            logger.warning(
                "crawl.classifier_error",
                extra={"domain_id": str(target.domain_id), "error_type": type(exc).__name__},
            )
            return ContactClassification(
                department=Department.UNKNOWN, confidence=0.0, rule_id=CLASSIFIER_ERROR_RULE
            )

    async def _save(
        self,
        session: AsyncSession,
        target: queries.DomainTarget,
        item: SiteContact,
        verdict: ContactClassification,
        known: set[tuple[ContactType, str]],
        now: datetime,
        counters: dict[str, int],
    ) -> None:
        """R31 e R33: contato novo = evidência + contato num SAVEPOINT; existente = só contato."""
        contact = item.contact
        is_new = (contact.type, contact.normalized_value) not in known
        try:
            saved = await self._try_save(session, target, item, verdict, now, is_new)
        except ValueError as exc:  # inclui UnicodeError; só este contato é descartado (R29)
            logger.warning(
                "crawl.contact_discarded",
                extra={"domain_id": str(target.domain_id), "error_type": type(exc).__name__},
            )
            return
        if saved is None:
            _add(counters, "contacts.suppressed", 1)
            return
        _add(counters, "contacts.found", 1)
        _add(counters, f"contacts.department.{verdict.department.value.lower()}", 1)
        _add(counters, "contacts.personal", int(contact.looks_personal))
        _add(counters, "contacts.deobfuscated", int(contact.deobfuscated))

    async def _try_save(
        self,
        session: AsyncSession,
        target: queries.DomainTarget,
        item: SiteContact,
        verdict: ContactClassification,
        now: datetime,
        is_new: bool,
    ) -> UUID | None:
        try:
            if is_new:
                async with session.begin_nested():
                    saved = await self._upsert(
                        session, target, item, verdict, now, with_evidence=True
                    )
                    if saved is None:
                        raise _Suppressed
            else:
                saved = await self._upsert(session, target, item, verdict, now, with_evidence=False)
        except _Suppressed:
            return None
        return saved

    async def _upsert(
        self,
        session: AsyncSession,
        target: queries.DomainTarget,
        item: SiteContact,
        verdict: ContactClassification,
        now: datetime,
        *,
        with_evidence: bool,
    ) -> UUID | None:
        contact = item.contact
        evidence_id = None
        if with_evidence:
            evidence_id = await evidence_repo.add_evidence(
                session,
                EvidenceCreate(
                    domain_id=target.domain_id,
                    company_id=None,
                    source_type=contact.source_type,
                    kind=EvidenceKind.CONTACT_PUBLISHED,
                    source_url=contact.page_url.translate(_FORBIDDEN_CHARS),
                    excerpt=item.excerpt.translate(_FORBIDDEN_CHARS),
                    captured_at=item.captured_at,
                ),
                now=now,
            )
        return await contacts_repo.upsert_contact(
            session,
            ContactUpsert(
                type=contact.type,
                normalized_value=contact.normalized_value,
                origin=ContactOrigin.SITE,
                domain_id=target.domain_id,
                department=verdict.department,
                department_confidence=verdict.confidence,
                rule_id=verdict.rule_id,
                evidence_id=evidence_id,
                looks_personal=contact.looks_personal,
                deobfuscated=contact.deobfuscated,
            ),
            pepper=self._deps.settings.pepper,
            now=now,
        )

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


class _Suppressed(Exception):
    """Interna: desfaz o SAVEPOINT do contato cujo `upsert_contact` devolveu `None` (R31)."""


def _add(counters: dict[str, int], key: str, value: int) -> None:
    if value:
        counters[key] = counters.get(key, 0) + value
