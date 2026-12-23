"""Avaliador de candidatos: lê, extrai, decide e persiste (spec 03, §6.3, R19–R30)."""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.normalize import is_free_email_domain, normalize_fqdn, registrable_domain
from app.domain.deps import Deps
from app.domain.enums import DecidedBy, DomainLinkKind, DomainLinkStatus, DomainSource, FetchStatus
from app.repositories import company_domains as links_repo
from app.repositories import domains as domains_repo
from app.repositories import evidence as evidence_repo
from app.repositories.models import CompanyRow
from app.repositories.types import LinkDecision, LinkProposal
from app.services.domain_discovery import queries
from app.services.domain_discovery.blocklist import BlockCategory, Blocklist
from app.services.domain_discovery.candidates import Candidate
from app.services.domain_discovery.constants import (
    IDENTITY_MAX_PAGES,
    RULE_VERSION,
    STRONG_SOURCES,
)
from app.services.domain_discovery.decision import (
    EvidenceSummary,
    RuleDecision,
    decide,
    overrides_llm_confirmation,
)
from app.services.domain_discovery.evidence import (
    PageFindings,
    build_evidence,
    classify_cnpjs,
    extract_cnpjs,
    find_ddd,
    find_locality,
)
from app.services.domain_discovery.name_similarity import (
    NameKey,
    NameMatch,
    name_keys,
    name_score,
)
from app.services.domain_discovery.pages import (
    HomeRead,
    IdentityPage,
    PageText,
    ReadStatus,
    plain_text,
    read_home,
    read_secondary,
)
from app.services.domain_discovery.shared_domains import (
    apply_registry_root_count,
    apply_root_threshold,
)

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
            kinds = (candidate.kind, *also_kinds)
            target = _redirect_target(fqdn, home.final_url)
            if target is None:
                return await self._decide(company, candidate, fqdn, kinds, home)
            return await self._redirected(company, candidate, fqdn, target, kinds, home)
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

    async def _decide(
        self,
        company: CompanyRow,
        candidate: Candidate,
        fqdn: str,
        kinds: tuple[DomainLinkKind, ...],
        home: HomeRead,
        *,
        redirected_from: str | None = None,
    ) -> EvaluationResult:
        pages = await self._read_pages(company, home)
        keys = name_keys(company.trade_name, company.legal_name or "")
        findings = _findings(company, fqdn, pages, keys)
        summary = _summary(company, findings, keys)
        now = self._deps.clock.now()
        threshold = self._deps.settings.shared_domain_root_threshold
        kept: list[DomainLinkKind] = []
        newly_shared = False
        async with self._deps.session_factory() as session, session.begin():
            domain = await domains_repo.get_or_create_domain(session, fqdn)
            shared = domain.is_shared
            if candidate.source is DomainSource.REGISTRY_EMAIL and redirected_from is None:
                registry = await queries.registry_view(session, company.cnpj)  # R26
                shared = (
                    await apply_registry_root_count(
                        session, domain.id, registry, threshold=threshold, now=now
                    )
                    or shared
                )
            verdict = decide(summary, candidate.source, block_category=None, shared=shared)
            if redirected_from is not None:  # R13
                verdict = replace(
                    verdict, reasons=(*verdict.reasons, f"REDIRECTED_FROM:{redirected_from}")
                )
            if verdict.status is DomainLinkStatus.CONFIRMED and DomainLinkKind.WEBSITE not in kinds:
                kinds = (*kinds, DomainLinkKind.WEBSITE)  # R2: vínculo espelho de EMAIL
            link_ids = {
                kind: await links_repo.propose_link(
                    session,
                    LinkProposal(
                        company_id=company.id,
                        domain_id=domain.id,
                        kind=kind,
                        source=candidate.source,
                    ),
                    now=now,
                )
                for kind in kinds
            }
            evidence_ids = [
                await evidence_repo.add_evidence(session, item, now=now)
                for item in build_evidence(
                    findings,
                    company_cnpj=company.cnpj,
                    domain_id=domain.id,
                    company_id=company.id,
                    now=now,
                )
            ]
            applied: list[bool] = []
            for kind, link_id in link_ids.items():
                await links_repo.attach_evidence(session, link_id, evidence_ids)
                if await _keeps_llm_confirmation(session, company, domain.id, kind, verdict):
                    kept.append(kind)  # R55: nada de decide_link
                    continue
                applied.append(
                    await links_repo.decide_link(
                        session,
                        _link_decision(company, domain.id, kind, candidate, verdict),
                        now=now,
                    )
                )
            if verdict.status is DomainLinkStatus.CONFIRMED and any(applied):
                newly_shared = await apply_root_threshold(  # R27
                    session, domain.id, threshold=threshold, now=now
                )
            if redirected_from is not None:
                await self._reject_original(session, company, redirected_from, fqdn, kinds, now)
        for _ in kept:
            logger.info(
                "domain.decision_kept",
                extra={
                    "company_id": str(company.id),
                    "domain_id": str(domain.id),
                    "domain": fqdn,
                    "reason": "LLM_CONFIRMATION_KEPT",
                },
            )
        if not any(applied):
            if kept:
                return EvaluationResult(
                    EvaluationOutcome.DISCARDED,
                    DomainLinkStatus.CONFIRMED,
                    ("LLM_CONFIRMATION_KEPT",),
                    {},
                )
            logger.info(
                "domain.decision_kept",
                extra={
                    "company_id": str(company.id),
                    "domain_id": str(domain.id),
                    "domain": fqdn,
                    "reason": "HIGHER_AUTHORITY",
                },
            )
            return EvaluationResult(EvaluationOutcome.DISCARDED, None, (), {})
        logger.info(
            "domain.decided",
            extra={
                "company_id": str(company.id),
                "domain_id": str(domain.id),
                "domain": fqdn,
                "source": candidate.source.value,
                "status": verdict.status.value,
                "decided_by": DecidedBy.RULE.value,
                "rule_version": RULE_VERSION,
                "reasons": list(verdict.reasons),
                "pages_read": len(pages),
            },
        )
        counters: dict[str, int] = {}
        if verdict.status is DomainLinkStatus.CONFIRMED:
            counters[f"domain.confirmed.{candidate.source.value.lower()}"] = 1
        if newly_shared:
            counters["domain.shared"] = 1
        return EvaluationResult(
            EvaluationOutcome.DECIDED, verdict.status, verdict.reasons, counters
        )

    async def _redirected(
        self,
        company: CompanyRow,
        candidate: Candidate,
        fqdn: str,
        target: str,
        kinds: tuple[DomainLinkKind, ...],
        home: HomeRead,
    ) -> EvaluationResult:
        """R13: a home do candidato levou a outro domínio registrável."""
        if self._is_free_email(target) or self._blocklist.category_of(target) is not None:
            return await self._redirect_blocked(company.id, candidate, fqdn, kinds)
        if await self._human_decided(company.id, target, candidate.kind):  # R5 no destino
            return EvaluationResult(EvaluationOutcome.DISCARDED, None, (), {})
        destination = Candidate(fqdn=target, source=candidate.source, kind=candidate.kind)
        return await self._decide(company, destination, target, kinds, home, redirected_from=fqdn)

    async def _redirect_blocked(
        self,
        company_id: UUID,
        candidate: Candidate,
        fqdn: str,
        kinds: tuple[DomainLinkKind, ...],
    ) -> EvaluationResult:
        reasons = ("REDIRECT_BLOCKLISTED",)
        counters = {"domain.blocklisted": 1}
        now = self._deps.clock.now()
        async with self._deps.session_factory() as session, session.begin():
            domain = await domains_repo.get_or_create_domain(session, fqdn)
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
                            status=DomainLinkStatus.REJECTED,
                            decided_by=DecidedBy.RULE,
                            inherited=False,
                            rule_version=RULE_VERSION,
                            confidence=0.0,
                            reasons=reasons,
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
                    "reason": "REDIRECT_BLOCKLISTED",
                },
            )
            return EvaluationResult(EvaluationOutcome.DISCARDED, None, (), counters)
        return EvaluationResult(
            EvaluationOutcome.DECIDED, DomainLinkStatus.REJECTED, reasons, counters
        )

    async def _reject_original(
        self,
        session: AsyncSession,
        company: CompanyRow,
        original: str,
        target: str,
        kinds: tuple[DomainLinkKind, ...],
        now: datetime,
    ) -> None:
        """R13: o `CANDIDATE` que ficou no domínio original vira `REJECTED`."""
        for kind in kinds:
            view = await queries.link_view(session, company.id, original, kind)
            if view is None or view.status is not DomainLinkStatus.CANDIDATE:
                continue
            await links_repo.decide_link(
                session,
                LinkDecision(
                    company_id=company.id,
                    domain_id=view.domain_id,
                    kind=kind,
                    source=view.source,
                    status=DomainLinkStatus.REJECTED,
                    decided_by=DecidedBy.RULE,
                    inherited=False,
                    rule_version=RULE_VERSION,
                    confidence=0.0,
                    reasons=(f"REDIRECTED_TO:{target}",),
                ),
                now=now,
            )

    async def _read_pages(self, company: CompanyRow, home: HomeRead) -> list[IdentityPage]:
        if home.page is None:  # pragma: no cover - READ sempre traz a página
            return []
        pages = [home.page]
        if _has_company_cnpj(company, home.page.text):  # R12: para no CNPJ da empresa
            return pages
        limit = min(IDENTITY_MAX_PAGES, self._deps.settings.max_pages_per_domain)
        secondary = await read_secondary(
            self._deps.fetcher,
            home,
            max_pages=limit,
            stop=lambda text: _has_company_cnpj(company, text),
        )
        return [*pages, *secondary]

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


def _redirect_target(fqdn: str, final_url: str | None) -> str | None:
    """FQDN de destino quando o domínio registrável mudou; `None` se não houve redirecionamento."""
    if final_url is None:
        return None
    target = normalize_fqdn(final_url)
    if target is None or registrable_domain(target) == registrable_domain(fqdn):
        return None
    return target


async def _keeps_llm_confirmation(
    session: AsyncSession,
    company: CompanyRow,
    domain_id: UUID,
    kind: DomainLinkKind,
    verdict: RuleDecision,
) -> bool:
    """R55: confirmação do LLM só cai com fato novo (`overrides_llm_confirmation`)."""
    current = await links_repo.get_link(session, company.id, domain_id, kind)
    if current is None:
        return False
    confirmed_by_llm = (
        current.status is DomainLinkStatus.CONFIRMED and current.decided_by is DecidedBy.LLM
    )
    return confirmed_by_llm and not overrides_llm_confirmation(verdict)


def _has_company_cnpj(company: CompanyRow, text: PageText) -> bool:
    found = classify_cnpjs(extract_cnpjs(plain_text(text)), company.cnpj)
    return found.exact or found.same_root


def _findings(
    company: CompanyRow, fqdn: str, pages: list[IdentityPage], keys: list[NameKey]
) -> list[PageFindings]:
    scored: list[NameMatch | None] = [
        name_score(keys, page.text, candidate_fqdn=fqdn) if keys else None for page in pages
    ]
    best = max(
        (i for i, match in enumerate(scored) if match is not None),
        key=lambda i: scored[i].score if scored[i] is not None else 0.0,  # type: ignore[union-attr]
        default=None,
    )
    result: list[PageFindings] = []
    for index, page in enumerate(pages):
        text = plain_text(page.text)
        result.append(
            PageFindings(
                url=page.url,
                cnpjs=tuple(extract_cnpjs(text)),
                locality=find_locality(text, company.city, company.state),
                ddd=find_ddd(text, company.state),
                name=scored[index] if index == best else None,  # só a página de maior pontuação
            )
        )
    return result


def _summary(
    company: CompanyRow, findings: list[PageFindings], keys: list[NameKey]
) -> EvidenceSummary:
    found = classify_cnpjs([c for page in findings for c in page.cnpjs], company.cnpj)
    names = [page.name.score for page in findings if page.name is not None]
    return EvidenceSummary(
        readable=True,
        cnpj_exact=found.exact,
        cnpj_same_root=found.same_root,
        cnpj_other_root=found.other_root,
        distinct_cnpj_roots=found.distinct_roots,
        name_score=max(names) if names else None,
        name_too_generic=not keys,
    )


def _link_decision(
    company: CompanyRow,
    domain_id: UUID,
    kind: DomainLinkKind,
    candidate: Candidate,
    verdict: RuleDecision,
) -> LinkDecision:
    return LinkDecision(
        company_id=company.id,
        domain_id=domain_id,
        kind=kind,
        source=candidate.source,
        status=verdict.status,
        decided_by=DecidedBy.RULE,
        inherited=verdict.inherited,
        rule_version=RULE_VERSION,
        confidence=verdict.confidence,
        reasons=verdict.reasons,
    )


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
