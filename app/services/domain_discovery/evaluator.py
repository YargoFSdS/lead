"""Avaliador de candidatos: lê, extrai, decide e persiste (spec 03, §6.3, R19–R30)."""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

from app.core.normalize import is_free_email_domain, normalize_fqdn
from app.domain.deps import Deps
from app.domain.enums import DecidedBy, DomainLinkKind, DomainLinkStatus, DomainSource, FetchStatus
from app.repositories import company_domains as links_repo
from app.repositories import domains as domains_repo
from app.repositories.models import CompanyRow
from app.repositories.types import LinkDecision, LinkProposal
from app.services.domain_discovery import queries
from app.services.domain_discovery.blocklist import BlockCategory, Blocklist
from app.services.domain_discovery.candidates import Candidate
from app.services.domain_discovery.constants import RULE_VERSION, STRONG_SOURCES
from app.services.domain_discovery.decision import EvidenceSummary, decide
from app.services.domain_discovery.pages import ReadStatus, read_home

logger = logging.getLogger(__name__)

_NO_EVIDENCE = EvidenceSummary(
    readable=False,
    cnpj_exact=False,
    cnpj_same_root=False,
    cnpj_other_root=False,
    distinct_cnpj_roots=0,
    name_score=None,
)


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
        fqdn = _canonical(candidate.fqdn)
        if self._is_free_email(fqdn):  # R3: nem domínio, nem vínculo, nem página
            return EvaluationResult(EvaluationOutcome.DISCARDED, None, (), {})
        if await self._human_decided(company.id, fqdn, candidate.kind):  # R5
            return EvaluationResult(EvaluationOutcome.DISCARDED, None, (), {})
        category = self._blocklist.category_of(fqdn)
        if category is not None:  # R25
            return await self._blocked(
                company.id, candidate, fqdn, (candidate.kind, *also_kinds), category
            )
        home = await read_home(
            self._deps.fetcher,
            fqdn,
            host=host,
            allow_http_retry=candidate.source in STRONG_SOURCES,
        )
        if home.status is ReadStatus.READ:
            raise NotImplementedError("T3: CandidateEvaluator.decidir")
        if home.status is ReadStatus.TRANSIENT:
            return EvaluationResult(
                EvaluationOutcome.TRANSIENT,
                None,
                (),
                {},
                retry_after_seconds=home.retry_after_seconds,
            )
        return await self._unreadable(
            company.id,
            candidate,
            fqdn,
            (candidate.kind, *also_kinds),
            home.fetch_status,
            home.needs_js,
        )

    async def give_up_transient(self, company: CompanyRow, candidate: Candidate) -> None:
        """R7/R29: a última tentativa de origem forte vira ilegível e o vínculo fica CANDIDATE."""
        if candidate.source not in STRONG_SOURCES:
            return
        fqdn = _canonical(candidate.fqdn)
        now = self._deps.clock.now()
        async with self._deps.session_factory() as session, session.begin():
            domain = await domains_repo.get_or_create_domain(session, fqdn)
            await links_repo.propose_link(
                session,
                LinkProposal(
                    company_id=company.id,
                    domain_id=domain.id,
                    kind=candidate.kind,
                    source=candidate.source,
                ),
                now=now,
            )
        _log_unreadable(
            company.id,
            fqdn,
            candidate.source,
            None,
            persisted=True,
            reason="TRANSIENT_GAVE_UP",
        )

    async def _human_decided(self, company_id: UUID, fqdn: str, kind: DomainLinkKind) -> bool:
        async with self._deps.session_factory() as session:
            link = await queries.link_view(session, company_id, fqdn, kind)
        return link is not None and link.decided_by is DecidedBy.HUMAN

    async def _blocked(
        self,
        company_id: UUID,
        candidate: Candidate,
        fqdn: str,
        kinds: tuple[DomainLinkKind, ...],
        block_category: BlockCategory,
    ) -> EvaluationResult:
        counters = {"domain.blocklisted": 1}
        if candidate.source not in STRONG_SOURCES:  # heurística ou busca: nada é gravado
            return EvaluationResult(EvaluationOutcome.DISCARDED, None, (), counters)
        now = self._deps.clock.now()
        async with self._deps.session_factory() as session, session.begin():
            domain = await domains_repo.get_or_create_domain(session, fqdn)
            verdict = decide(
                _NO_EVIDENCE,
                candidate.source,
                block_category=block_category,
                shared=domain.is_shared,
            )
            applied: list[bool] = []
            for kind in kinds:
                await links_repo.propose_link(
                    session,
                    LinkProposal(
                        company_id=company_id,
                        domain_id=domain.id,
                        kind=kind,
                        source=candidate.source,
                    ),
                    now=now,
                )
                applied.append(
                    await links_repo.decide_link(
                        session,
                        LinkDecision(
                            company_id=company_id,
                            domain_id=domain.id,
                            kind=kind,
                            source=candidate.source,
                            status=verdict.status,
                            decided_by=DecidedBy.RULE,
                            inherited=verdict.inherited,
                            rule_version=RULE_VERSION,
                            confidence=verdict.confidence,
                            reasons=verdict.reasons,
                        ),
                        now=now,
                    )
                )
        if not all(applied):
            logger.info(
                "domain.decision_kept",
                extra={
                    "company_id": str(company_id),
                    "domain": fqdn,
                    "reason": f"BLOCKLISTED:{block_category.value}",
                },
            )
            return EvaluationResult(EvaluationOutcome.DISCARDED, None, (), counters)
        return EvaluationResult(
            EvaluationOutcome.DECIDED, verdict.status, verdict.reasons, counters
        )

    async def _unreadable(
        self,
        company_id: UUID,
        candidate: Candidate,
        fqdn: str,
        kinds: tuple[DomainLinkKind, ...],
        fetch_status: FetchStatus,
        needs_js: bool,
    ) -> EvaluationResult:
        strong = candidate.source in STRONG_SOURCES
        if not strong and not needs_js:
            _log_unreadable(
                company_id,
                fqdn,
                candidate.source,
                fetch_status,
                persisted=False,
                reason=_NO_READABLE,
            )
            return EvaluationResult(EvaluationOutcome.UNREADABLE, None, (_NO_READABLE,), {})
        now = self._deps.clock.now()
        async with self._deps.session_factory() as session, session.begin():
            domain = await domains_repo.get_or_create_domain(session, fqdn)
            if needs_js:  # R29: fato do domínio, vale também para heurística e busca
                await domains_repo.mark_needs_js(session, domain.id)
            if strong:
                for kind in kinds:
                    await links_repo.propose_link(
                        session,
                        LinkProposal(
                            company_id=company_id,
                            domain_id=domain.id,
                            kind=kind,
                            source=candidate.source,
                        ),
                        now=now,
                    )
        _log_unreadable(
            company_id,
            fqdn,
            candidate.source,
            fetch_status,
            persisted=strong,
            reason=_NO_READABLE,
            domain_id=domain.id,
        )
        counters = {"crawl.needs_js": 1} if needs_js else {}
        return EvaluationResult(EvaluationOutcome.UNREADABLE, None, (_NO_READABLE,), counters)


_NO_READABLE = "NO_READABLE_PAGE"


def _canonical(raw: str) -> str:
    fqdn = normalize_fqdn(raw)
    if fqdn is None:
        raise ValueError("invalid fqdn")
    return fqdn


def _log_unreadable(
    company_id: UUID,
    fqdn: str,
    source: DomainSource,
    fetch_status: FetchStatus | None,
    *,
    persisted: bool,
    reason: str,
    domain_id: UUID | None = None,
) -> None:
    logger.info(
        "domain.unreadable",
        extra={
            "company_id": str(company_id),
            "domain": fqdn,
            "domain_id": str(domain_id) if domain_id is not None else None,
            "source": source.value,
            "fetch_status": fetch_status.value if fetch_status is not None else None,
            "reason": reason,
            "persisted": persisted,
        },
    )
