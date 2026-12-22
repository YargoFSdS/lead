"""Exportação de contatos (spec 08, §5.3).

Nesta etapa: os dataclasses da spec e os stubs de `load_page` e `iter_contact_rows`.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import Clock
from app.domain.enums import (
    ContactOrigin,
    ContactType,
    Department,
    DomainLinkStatus,
    Eligibility,
    EvidenceKind,
)
from app.domain.models import ContactScoreInput
from app.domain.ports import SuppressionChecker
from app.repositories.models import (
    CompanyDomainEvidenceRow,
    CompanyDomainRow,
    CompanyRow,
    ContactCheckRow,
    ContactRow,
    DomainRow,
    EvidenceRow,
)
from app.services.export.rows import Candidate, LinkInfo

_MAX_PAGE_SIZE = 1000


@dataclass(frozen=True)
class ContactExportFilters:
    import_id: UUID | None = None
    types: frozenset[ContactType] | None = None
    departments: frozenset[Department] | None = None
    min_score: int = 0
    include_invalid: bool = False
    origins: frozenset[ContactOrigin] | None = None  # None => todas as origens
    include_personal: bool = True


@dataclass
class ExportStats:
    rows: int = 0
    excluded: dict[str, int] = field(default_factory=dict)  # motivo -> quantidade


def _contact_conditions(filters: ContactExportFilters) -> list[ColumnElement[bool]]:
    """Filtros de R13 que valem para o contato armazenado, de qualquer origem."""
    conds: list[ColumnElement[bool]] = []
    if filters.types is not None:
        conds.append(ContactRow.type.in_(filters.types))
    if filters.departments is not None:
        conds.append(ContactRow.department.in_(filters.departments))
    if filters.origins is not None:
        conds.append(ContactRow.origin.in_(filters.origins))
    if not filters.include_personal:
        conds.append(ContactRow.looks_personal.is_(False))
    return conds


async def load_page(
    session: AsyncSession,
    filters: ContactExportFilters,
    *,
    after_cnpj: str | None,
    page_size: int,
) -> tuple[list[Candidate], str | None]:
    """Uma página de empresas `ELIGIBLE` (por `cnpj`) e seus pares (empresa, contato).

    Quatro consultas, qualquer que seja o tamanho da página (R12, R13, R17).
    """
    if not 1 <= page_size <= _MAX_PAGE_SIZE:
        raise ValueError("page_size fora do intervalo de 1 a 1000")
    company_query = (
        select(CompanyRow)
        .where(CompanyRow.eligibility == Eligibility.ELIGIBLE)
        .order_by(CompanyRow.cnpj)
        .limit(page_size)
    )
    if after_cnpj is not None:
        company_query = company_query.where(CompanyRow.cnpj > after_cnpj)
    if filters.import_id is not None:
        company_query = company_query.where(CompanyRow.import_id == filters.import_id)
    companies = list((await session.execute(company_query)).scalars())
    if not companies:
        return [], None
    by_id = {c.id: c for c in companies}
    conds = _contact_conditions(filters)

    candidates: list[Candidate] = []

    def build(
        company: CompanyRow,
        contact: ContactRow,
        check: ContactCheckRow | None,
        evidence: EvidenceRow | None,
        domain: DomainRow | None,
        links: tuple[LinkInfo, ...],
    ) -> Candidate:
        return Candidate(
            cnpj=company.cnpj,
            legal_name=company.legal_name,
            trade_name=company.trade_name,
            city=company.city,
            state=company.state,
            contact_type=contact.type,
            value=contact.normalized_value,
            origin=contact.origin,
            department=contact.department,
            department_confidence=contact.department_confidence,
            looks_personal=contact.looks_personal,
            deobfuscated=contact.deobfuscated,
            first_seen_at=contact.first_seen_at,
            last_seen_at=contact.last_seen_at,
            evidence_id=contact.evidence_id,
            evidence_url=evidence.source_url if evidence else None,
            evidence_captured_at=evidence.captured_at if evidence else None,
            domain_fqdn=domain.fqdn if domain else None,
            domain_registrable=domain.registrable_domain if domain else None,
            domain_is_shared=domain.is_shared if domain else False,
            links=links,
            check_status=check.status if check else None,
            check_line_type=check.line_type if check else None,
            check_checked_at=check.checked_at if check else None,
            check_expires_at=check.expires_at if check else None,
        )

    def with_extras(query: Any) -> Any:
        return (
            query.outerjoin(
                ContactCheckRow,
                (ContactCheckRow.type == ContactRow.type)
                & (ContactCheckRow.value_hash == ContactRow.value_hash),
            )
            .outerjoin(EvidenceRow, EvidenceRow.id == ContactRow.evidence_id)
            .where(*conds)
        )

    own = with_extras(
        select(ContactRow, ContactCheckRow, EvidenceRow).where(ContactRow.company_id.in_(by_id))
    )
    for contact, check, evidence in (await session.execute(own)).all():
        candidates.append(build(by_id[contact.company_id], contact, check, evidence, None, ()))

    kinds = func.array_agg(EvidenceRow.kind.distinct()).filter(EvidenceRow.kind.is_not(None))
    link_query = (
        select(CompanyDomainRow, DomainRow, kinds)
        .join(DomainRow, DomainRow.id == CompanyDomainRow.domain_id)
        .outerjoin(
            CompanyDomainEvidenceRow,
            CompanyDomainEvidenceRow.company_domain_id == CompanyDomainRow.id,
        )
        .outerjoin(EvidenceRow, EvidenceRow.id == CompanyDomainEvidenceRow.evidence_id)
        .where(
            CompanyDomainRow.company_id.in_(by_id),
            CompanyDomainRow.status == DomainLinkStatus.CONFIRMED,
        )
        .group_by(CompanyDomainRow.id, DomainRow.id)
    )
    links: dict[tuple[Any, Any], list[LinkInfo]] = {}
    domains: dict[Any, DomainRow] = {}
    for link, domain, evidence_kinds in (await session.execute(link_query)).all():
        domains[domain.id] = domain
        links.setdefault((link.company_id, link.domain_id), []).append(
            LinkInfo(
                kind=link.kind,
                source=link.source,
                inherited=link.inherited,
                decided_by=link.decided_by,
                evidence_kinds=frozenset(EvidenceKind(k) for k in (evidence_kinds or [])),
            )
        )
    if domains:
        site = with_extras(
            select(ContactRow, ContactCheckRow, EvidenceRow).where(
                ContactRow.domain_id.in_(domains)
            )
        )
        by_domain: dict[Any, list[tuple[ContactRow, ContactCheckRow | None, EvidenceRow | None]]]
        by_domain = {}
        for contact, check, evidence in (await session.execute(site)).all():
            by_domain.setdefault(contact.domain_id, []).append((contact, check, evidence))
        for (company_id, domain_id), infos in links.items():
            ordered = tuple(sorted(infos, key=lambda i: (i.kind.value, i.source.value)))
            for contact, check, evidence in by_domain.get(domain_id, []):
                candidates.append(
                    build(by_id[company_id], contact, check, evidence, domains[domain_id], ordered)
                )
    candidates.sort(key=lambda x: (x.cnpj, x.contact_type.value, x.value))
    return candidates, companies[-1].cnpj


def iter_contact_rows(
    session_factory: async_sessionmaker[AsyncSession],
    checker: SuppressionChecker,
    scorer: Callable[[ContactScoreInput], int],
    clock: Clock,
    filters: ContactExportFilters,
    stats: ExportStats,
    *,
    page_size: int,
) -> AsyncIterator[tuple[str, ...]]:
    raise NotImplementedError("T8: iter_contact_rows")
