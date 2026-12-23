"""Leituras próprias da T3 (somente select, sem escrita)."""

from collections.abc import Sequence
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import (
    ContactOrigin,
    ContactType,
    DecidedBy,
    DomainLinkKind,
    DomainLinkStatus,
    DomainSource,
    EvidenceKind,
    JobItemStatus,
    Step,
)
from app.repositories.models import (
    CompanyDomainEvidenceRow,
    CompanyDomainRow,
    CompanyRow,
    ContactRow,
    DomainRow,
    EvidenceRow,
    JobItemRow,
    RegistryRecordRow,
)
from app.services.domain_discovery.constants import (
    RULE_VERSION,
    RULE_VERSION_SINCE,
    STRONG_SOURCES,
)
from app.services.domain_discovery.views import EvidenceView, LinkView, RegistryView

_INHERITED_REASON = "INHERITED_FROM_ROOT"
_REVOKED_REASON = "INHERITANCE_REVOKED"


def _link_view(link: CompanyDomainRow, domain: DomainRow) -> LinkView:
    return LinkView(
        link_id=link.id,
        domain_id=domain.id,
        fqdn=domain.fqdn,
        kind=link.kind,
        source=link.source,
        status=link.status,
        decided_by=link.decided_by,
        rule_version=link.rule_version,
        checked_at=link.checked_at,
        created_at=link.created_at,
        reasons=tuple(link.reasons),
        domain_is_shared=domain.is_shared,
    )


async def registry_contact_email_domains(session: AsyncSession, company_id: UUID) -> list[str]:
    # O corte no "@" é no SQL: a parte local nunca chega ao Python da T3.
    domain_part = func.split_part(ContactRow.normalized_value, "@", 2)
    stmt = (
        select(domain_part)
        .where(
            ContactRow.company_id == company_id,
            ContactRow.type == ContactType.EMAIL,
            ContactRow.origin == ContactOrigin.REGISTRY,
        )
        .distinct()
        .order_by(domain_part)
    )
    return list((await session.execute(stmt)).scalars().all())


async def registry_view(session: AsyncSession, cnpj: str) -> RegistryView | None:
    stmt = select(RegistryRecordRow).where(RegistryRecordRow.cnpj == cnpj)
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        return None
    return RegistryView(
        email_domain=row.email_domain,
        email_domain_kind=row.email_domain_kind,
        email_domain_root_count=row.email_domain_root_count,
    )


async def known_links(session: AsyncSession, company_id: UUID) -> list[LinkView]:
    stmt = (
        select(CompanyDomainRow, DomainRow)
        .join(DomainRow, DomainRow.id == CompanyDomainRow.domain_id)
        .where(
            CompanyDomainRow.company_id == company_id,
            CompanyDomainRow.source.in_(list(STRONG_SOURCES)),
        )
        .order_by(CompanyDomainRow.created_at, DomainRow.fqdn)
    )
    rows = (await session.execute(stmt)).all()
    return [_link_view(link, domain) for link, domain in rows]


async def link_view(
    session: AsyncSession, company_id: UUID, fqdn: str, kind: DomainLinkKind
) -> LinkView | None:
    stmt = (
        select(CompanyDomainRow, DomainRow)
        .join(DomainRow, DomainRow.id == CompanyDomainRow.domain_id)
        .where(
            CompanyDomainRow.company_id == company_id,
            DomainRow.fqdn == fqdn,
            CompanyDomainRow.kind == kind,
        )
    )
    found = (await session.execute(stmt)).one_or_none()
    if found is None:
        return None
    link, domain = found
    return _link_view(link, domain)


async def has_new_signal(session: AsyncSession, company_id: UUID, *, since: datetime) -> bool:
    """R1 (D3-6, iii): sinal que fura a validade de `domain_ttl_days`.

    (i) vínculo informado candidato criado desde `since`; (ii) contato de e-mail do cadastro
    novo desde `since`; (iii) regra nova (R1 iii, decisão de 2026-12-23): vínculo de origem forte
    que não foi decidido por HUMAN e ainda não passou pela etapa DOMAIN_FREE com a regra atual.
    """
    link_stmt = (
        select(CompanyDomainRow.id)
        .where(
            CompanyDomainRow.company_id == company_id,
            CompanyDomainRow.status == DomainLinkStatus.CANDIDATE,
            CompanyDomainRow.decided_by.is_(None),
            CompanyDomainRow.source.in_([DomainSource.INFORMED, DomainSource.IMPORT_EMAIL]),
            CompanyDomainRow.created_at > since,
        )
        .limit(1)
    )
    if (await session.execute(link_stmt)).first() is not None:
        return True
    contact_stmt = (
        select(ContactRow.id)
        .where(
            ContactRow.company_id == company_id,
            ContactRow.type == ContactType.EMAIL,
            ContactRow.origin == ContactOrigin.REGISTRY,
            ContactRow.first_seen_at > since,
        )
        .limit(1)
    )
    if (await session.execute(contact_stmt)).first() is not None:
        return True
    concluiu_com_regra_atual = (
        select(JobItemRow.id)
        .where(
            JobItemRow.company_id == company_id,
            JobItemRow.step == Step.DOMAIN_FREE,
            JobItemRow.status.in_([JobItemStatus.DONE, JobItemStatus.FAILED]),
            JobItemRow.updated_at >= RULE_VERSION_SINCE,
        )
        .exists()
    )
    regra_nova_stmt = (
        select(CompanyDomainRow.id)
        .where(
            CompanyDomainRow.company_id == company_id,
            CompanyDomainRow.source.in_(list(STRONG_SOURCES)),
            or_(
                CompanyDomainRow.decided_by.is_(None),
                CompanyDomainRow.decided_by != DecidedBy.HUMAN,
            ),
            ~concluiu_com_regra_atual,
        )
        .limit(1)
    )
    return (await session.execute(regra_nova_stmt)).first() is not None


async def domain_links(
    session: AsyncSession, company_id: UUID, domain_id: UUID
) -> list[CompanyDomainRow]:
    """Todos os vínculos da empresa com o domínio, de qualquer tipo."""
    stmt = (
        select(CompanyDomainRow)
        .where(CompanyDomainRow.company_id == company_id, CompanyDomainRow.domain_id == domain_id)
        .execution_options(populate_existing=True)
    )
    return list((await session.execute(stmt)).scalars().all())


async def root_confirmed_links(
    session: AsyncSession,
    cnpj_root: str,
    *,
    exclude_company_id: UUID,
    now: datetime,
    ttl_days: int,
) -> list[LinkView]:
    """Origens de herança (R4): originais, decididas por HUMAN, ou por RULE fresca e vigente."""
    stmt = (
        select(CompanyDomainRow, DomainRow)
        .join(DomainRow, DomainRow.id == CompanyDomainRow.domain_id)
        .join(CompanyRow, CompanyRow.id == CompanyDomainRow.company_id)
        .where(
            CompanyRow.cnpj_root == cnpj_root,
            CompanyDomainRow.company_id != exclude_company_id,
            CompanyDomainRow.status == DomainLinkStatus.CONFIRMED,
            # R4: só vínculo original serve de origem; herdado não reherda (sem eco). `inherited`
            # sozinho não basta: a R20 (CNPJ_SAME_ROOT, lido na página) também o grava `true`.
            CompanyDomainRow.source != DomainSource.GROUP,
            ~CompanyDomainRow.reasons.contains([_INHERITED_REASON]),
            or_(
                CompanyDomainRow.decided_by == DecidedBy.HUMAN,
                and_(
                    CompanyDomainRow.decided_by == DecidedBy.RULE,
                    CompanyDomainRow.rule_version == RULE_VERSION,
                    CompanyDomainRow.checked_at > now - timedelta(days=ttl_days),
                ),
            ),
        )
        .order_by(DomainRow.fqdn, CompanyDomainRow.created_at)
    )
    rows = (await session.execute(stmt)).all()
    return [_link_view(link, domain) for link, domain in rows]


async def inherited_group_links(session: AsyncSession, company_id: UUID) -> list[LinkView]:
    """Vínculos `CONFIRMED` desta empresa vindos de herança (motivo `INHERITED_FROM_ROOT`)."""
    stmt = (
        select(CompanyDomainRow, DomainRow)
        .join(DomainRow, DomainRow.id == CompanyDomainRow.domain_id)
        .where(
            CompanyDomainRow.company_id == company_id,
            CompanyDomainRow.status == DomainLinkStatus.CONFIRMED,
            CompanyDomainRow.reasons.contains([_INHERITED_REASON]),
            CompanyDomainRow.decided_by == DecidedBy.RULE,
        )
        .order_by(DomainRow.fqdn, CompanyDomainRow.created_at)
    )
    rows = (await session.execute(stmt)).all()
    return [_link_view(link, domain) for link, domain in rows]


async def pending_revoked_links(session: AsyncSession, company_id: UUID) -> list[LinkView]:
    """Vínculos próprios revogados (R4) ainda sem avaliação própria da regra vigente."""
    stmt = (
        select(CompanyDomainRow, DomainRow)
        .join(DomainRow, DomainRow.id == CompanyDomainRow.domain_id)
        .where(
            CompanyDomainRow.company_id == company_id,
            CompanyDomainRow.status == DomainLinkStatus.REVIEW_REQUIRED,
            CompanyDomainRow.decided_by == DecidedBy.RULE,
            CompanyDomainRow.reasons.contains([_REVOKED_REASON]),
            or_(
                CompanyDomainRow.rule_version.is_(None),
                CompanyDomainRow.rule_version != RULE_VERSION,
            ),
        )
        .order_by(DomainRow.fqdn, CompanyDomainRow.created_at)
    )
    rows = (await session.execute(stmt)).all()
    return [_link_view(link, domain) for link, domain in rows]


async def link_status_summary(session: AsyncSession, company_id: UUID) -> tuple[bool, bool]:
    stmt = (
        select(CompanyDomainRow.status)
        .where(
            CompanyDomainRow.company_id == company_id,
            CompanyDomainRow.status.in_(
                [DomainLinkStatus.CONFIRMED, DomainLinkStatus.REVIEW_REQUIRED]
            ),
        )
        .distinct()
    )
    statuses = set((await session.execute(stmt)).scalars().all())
    return (
        DomainLinkStatus.CONFIRMED in statuses,
        DomainLinkStatus.REVIEW_REQUIRED in statuses,
    )


async def shared_among(session: AsyncSession, fqdns: Sequence[str]) -> set[str]:
    stmt = select(DomainRow.fqdn).where(
        DomainRow.fqdn.in_(list(fqdns)), DomainRow.is_shared.is_(True)
    )
    return set((await session.execute(stmt)).scalars().all())


async def rejected_fqdns(session: AsyncSession, company_id: UUID) -> set[str]:
    """R36: domínios com vínculo REJECTED da empresa (descarte da busca)."""
    stmt = (
        select(DomainRow.fqdn)
        .join(CompanyDomainRow, CompanyDomainRow.domain_id == DomainRow.id)
        .where(
            CompanyDomainRow.company_id == company_id,
            CompanyDomainRow.status == DomainLinkStatus.REJECTED,
        )
    )
    return set((await session.execute(stmt)).scalars().all())


_MOTIVOS_QUE_IMPEDEM_MATCHER = ("DOMAIN_SHARED", "MANY_CNPJ_ROOTS", "PROMPT_INJECTION_SUSPECTED")
_ORDEM_DOS_TIPOS_DE_EVIDENCIA = {
    EvidenceKind.CNPJ_EXACT: 0,
    EvidenceKind.CNPJ_SAME_ROOT: 1,
    EvidenceKind.CNPJ_OTHER_ROOT: 2,
    EvidenceKind.NAME_MATCH: 3,
    EvidenceKind.CITY_STATE: 4,
    EvidenceKind.AREA_CODE: 5,
}


async def matcher_eligible_links(
    session: AsyncSession, company_id: UUID, *, limit: int
) -> list[LinkView]:
    """R40: vínculos que o matcher pode revisar, os de `checked_at` mais recente primeiro.

    A blocklist não entra aqui: a assinatura não recebe o `Blocklist` e o vínculo elegível
    já está `REVIEW_REQUIRED` (domínio de blocklist nunca passa da R25).
    """
    tem_nome = (
        select(CompanyDomainEvidenceRow.company_domain_id)
        .join(EvidenceRow, EvidenceRow.id == CompanyDomainEvidenceRow.evidence_id)
        .where(
            CompanyDomainEvidenceRow.company_domain_id == CompanyDomainRow.id,
            EvidenceRow.kind == EvidenceKind.NAME_MATCH,
        )
        .exists()
    )
    stmt = (
        select(CompanyDomainRow, DomainRow)
        .join(DomainRow, DomainRow.id == CompanyDomainRow.domain_id)
        .where(
            CompanyDomainRow.company_id == company_id,
            CompanyDomainRow.status == DomainLinkStatus.REVIEW_REQUIRED,
            CompanyDomainRow.decided_by == DecidedBy.RULE,
            CompanyDomainRow.source.in_([DomainSource.HEURISTIC, DomainSource.SEARCH]),
            CompanyDomainRow.reasons.contains(["NAME_COMPATIBLE", "WEAK_ORIGIN"]),
            *[~CompanyDomainRow.reasons.contains([m]) for m in _MOTIVOS_QUE_IMPEDEM_MATCHER],
            DomainRow.is_shared.is_(False),
            tem_nome,
        )
        .order_by(CompanyDomainRow.checked_at.desc().nulls_last(), DomainRow.fqdn)
        .limit(limit)
    )
    rows = (await session.execute(stmt)).all()
    return [_link_view(link, domain) for link, domain in rows]


async def link_evidence(session: AsyncSession, link_id: UUID) -> list[EvidenceView]:
    """Evidências ligadas ao vínculo, na ordem estável da R18."""
    ordem_do_tipo = case(
        _ORDEM_DOS_TIPOS_DE_EVIDENCIA,
        value=EvidenceRow.kind,
        else_=len(_ORDEM_DOS_TIPOS_DE_EVIDENCIA),
    )
    stmt = (
        select(EvidenceRow)
        .join(CompanyDomainEvidenceRow, CompanyDomainEvidenceRow.evidence_id == EvidenceRow.id)
        .where(CompanyDomainEvidenceRow.company_domain_id == link_id)
        .order_by(ordem_do_tipo, EvidenceRow.source_url, EvidenceRow.id)
    )
    rows = (await session.execute(stmt)).scalars().all()
    return [
        EvidenceView(
            evidence_id=row.id,
            kind=row.kind,
            source_type=row.source_type,
            source_url=row.source_url,
            excerpt=row.excerpt,
            captured_at=row.captured_at,
        )
        for row in rows
    ]
