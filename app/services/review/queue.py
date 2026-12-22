"""Fila de revisão: linha de `REVIEW_REQUIRED` (spec 08, R20 e R18; plano T8-26)."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from urllib.parse import unquote
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.normalize import normalize_email, normalize_phone_br
from app.domain.enums import (
    ContactType,
    DecidedBy,
    DomainLinkKind,
    DomainLinkStatus,
    DomainSource,
)
from app.domain.ports import SuppressionChecker
from app.repositories.models import (
    CompanyDomainEvidenceRow,
    CompanyDomainRow,
    CompanyRow,
    DomainRow,
    EvidenceRow,
)
from app.repositories.suppression import REDACTED, REDACTED_URL
from app.services.export.csv_safety import join_sanitized, sanitize_cell
from app.services.export.formatting import bool_cell, iso_z, ratio_cell

_URL_LIMIT = 3
_EXCERPT_LIMIT = 200
_URL_SEPARATOR = " | "


@dataclass(frozen=True, slots=True)
class ReviewLinkData:
    """Campos de uma linha da fila (R20).

    `evidences` = (source_url, excerpt), mais recente primeiro.
    """

    company_domain_id: UUID
    cnpj: str
    razao_social: str | None
    nome_fantasia: str | None
    cidade: str | None
    uf: str | None
    dominio: str
    tipo_vinculo: DomainLinkKind
    vinculo_origem: DomainSource
    decidido_por: DecidedBy | None
    confianca: Decimal | None
    reasons: tuple[str, ...]
    evidences: tuple[tuple[str, str], ...]
    dominio_compartilhado: bool
    versao_regra: str
    verificado_em: datetime | None


# Candidatos a contato em texto livre. Regex local e conservadora (a T8 não importa de
# `contact_extraction`): pega mais do que menos, e o normalizador compartilhado descarta o lixo.
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"\+?\d[\d\s().\-]{8,}\d")
Candidate = tuple[ContactType, str]


def _texts(value: str) -> tuple[str, ...]:
    """O texto e, se a URL trouxer `%40` e afins, a forma decodificada."""
    decoded = unquote(value)
    return (value,) if decoded == value else (value, decoded)


def _candidates(value: str) -> set[Candidate]:
    found: set[Candidate] = set()
    for text in _texts(value):
        for match in _EMAIL_RE.findall(text):
            email = normalize_email(match)
            if email is not None:
                found.add((ContactType.EMAIL, email))
        for match in _PHONE_RE.findall(text):
            phone = normalize_phone_br(match)
            if phone is not None:
                found.add((ContactType.PHONE, phone))
    return found


def _hits(value: str, suppressed: set[Candidate]) -> bool:
    return bool(suppressed) and not _candidates(value).isdisjoint(suppressed)


async def _scrub_evidences(
    checker: SuppressionChecker,
    pages: dict[UUID, list[tuple[str, str]]],
) -> dict[UUID, list[tuple[str, str]]]:
    """Esconde URL e trecho com e-mail ou telefone suprimido (R20); uma consulta por página.

    O `add_suppression` só redige evidência de contato apagado; o valor que aparece só no texto
    ou na URL da evidência é pego aqui. A célula sai vazia (marcas de redação), nunca mascarada.
    Erro do verificador propaga, como na exportação de contatos: o stream falha, sem linha parcial.
    """
    candidates: set[Candidate] = set()
    for evidences in pages.values():
        for url, excerpt in evidences:
            if url != REDACTED_URL:
                candidates |= _candidates(url)
            if excerpt != REDACTED:
                candidates |= _candidates(excerpt)
    suppressed = (
        await checker.filter_suppressed(sorted(candidates, key=lambda c: (c[0].value, c[1])))
        if candidates
        else set()
    )
    if not suppressed:
        return pages
    return {
        link_id: [
            (
                REDACTED_URL if _hits(url, suppressed) else url,
                REDACTED if _hits(excerpt, suppressed) else excerpt,
            )
            for url, excerpt in evidences
        ]
        for link_id, evidences in pages.items()
    }


def _urls_cell(evidences: tuple[tuple[str, str], ...]) -> str:
    urls = [url for url, _ in evidences if url != REDACTED_URL][:_URL_LIMIT]
    return sanitize_cell(_URL_SEPARATOR.join(urls))


def _excerpt_cell(evidences: tuple[tuple[str, str], ...]) -> str:
    if not evidences:
        return ""
    excerpt = evidences[0][1]
    if excerpt == REDACTED:
        return ""
    return sanitize_cell(excerpt[:_EXCERPT_LIMIT])


def build_review_row(data: ReviewLinkData) -> tuple[str, ...]:
    """Devolve as 19 células de R20, já sanitizadas (R18); `decisao` e `motivo_decisao` vazias."""
    return (
        str(data.company_domain_id),
        sanitize_cell(data.cnpj),
        sanitize_cell(data.razao_social),
        sanitize_cell(data.nome_fantasia),
        sanitize_cell(data.cidade),
        sanitize_cell(data.uf),
        sanitize_cell(data.dominio),
        data.tipo_vinculo.value,
        data.vinculo_origem.value,
        data.decidido_por.value if data.decidido_por is not None else "",
        ratio_cell(data.confianca),
        join_sanitized(data.reasons),
        _urls_cell(data.evidences),
        _excerpt_cell(data.evidences),
        bool_cell(data.dominio_compartilhado),
        sanitize_cell(data.versao_regra),
        iso_z(data.verificado_em),
        "",
        "",
    )


_MAX_PAGE_SIZE = 1000


def iter_review_queue(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    import_id: UUID | None,
    page_size: int,
    suppression: SuppressionChecker,
) -> AsyncIterator[tuple[str, ...]]:
    """Linhas da fila de revisão, página a página (R20); `page_size` inválido falha já."""
    if not 1 <= page_size <= _MAX_PAGE_SIZE:
        raise ValueError("page_size fora do intervalo de 1 a 1000")
    return _iter_review_rows(session_factory, import_id, page_size, suppression)


async def _iter_review_rows(
    session_factory: async_sessionmaker[AsyncSession],
    import_id: UUID | None,
    page_size: int,
    suppression: SuppressionChecker,
) -> AsyncIterator[tuple[str, ...]]:
    after_cnpj: str | None = None
    while True:
        async with session_factory() as session, session.begin():
            rows, after_cnpj = await _load_review_page(
                session, suppression, import_id, after_cnpj=after_cnpj, page_size=page_size
            )
        for row in rows:
            yield row
        if after_cnpj is None:
            return


async def _load_review_page(
    session: AsyncSession,
    suppression: SuppressionChecker,
    import_id: UUID | None,
    *,
    after_cnpj: str | None,
    page_size: int,
) -> tuple[list[tuple[str, ...]], str | None]:
    """Uma página de empresas com vínculo `REVIEW_REQUIRED` (por `cnpj`) e as linhas delas."""
    review_companies = select(CompanyDomainRow.company_id).where(
        CompanyDomainRow.status == DomainLinkStatus.REVIEW_REQUIRED
    )
    company_query = (
        select(CompanyRow)
        .where(CompanyRow.id.in_(review_companies))
        .order_by(CompanyRow.cnpj)
        .limit(page_size)
    )
    if after_cnpj is not None:
        company_query = company_query.where(CompanyRow.cnpj > after_cnpj)
    if import_id is not None:
        company_query = company_query.where(CompanyRow.import_id == import_id)
    companies = list((await session.execute(company_query)).scalars())
    if not companies:
        return [], None
    by_id = {c.id: c for c in companies}

    link_query = (
        select(CompanyDomainRow, DomainRow)
        .join(DomainRow, DomainRow.id == CompanyDomainRow.domain_id)
        .join(CompanyRow, CompanyRow.id == CompanyDomainRow.company_id)
        .where(
            CompanyDomainRow.company_id.in_(by_id),
            CompanyDomainRow.status == DomainLinkStatus.REVIEW_REQUIRED,
        )
        .order_by(CompanyRow.cnpj, DomainRow.fqdn, CompanyDomainRow.id)
    )
    links = (await session.execute(link_query)).all()
    link_ids = [link.id for link, _ in links]

    evidence_query = (
        select(CompanyDomainEvidenceRow.company_domain_id, EvidenceRow)
        .join(EvidenceRow, EvidenceRow.id == CompanyDomainEvidenceRow.evidence_id)
        .where(CompanyDomainEvidenceRow.company_domain_id.in_(link_ids))
        .order_by(EvidenceRow.captured_at.desc(), EvidenceRow.id)
    )
    evidences: dict[UUID, list[tuple[str, str]]] = {}
    for link_id, evidence in (await session.execute(evidence_query)).all():
        evidences.setdefault(link_id, []).append((evidence.source_url, evidence.excerpt))

    evidences = await _scrub_evidences(suppression, evidences)

    rows: list[tuple[str, ...]] = []
    for link, domain in links:
        company = by_id[link.company_id]
        rows.append(
            build_review_row(
                ReviewLinkData(
                    company_domain_id=link.id,
                    cnpj=company.cnpj,
                    razao_social=company.legal_name,
                    nome_fantasia=company.trade_name,
                    cidade=company.city,
                    uf=company.state,
                    dominio=domain.fqdn,
                    tipo_vinculo=link.kind,
                    vinculo_origem=link.source,
                    decidido_por=link.decided_by,
                    confianca=link.confidence,
                    reasons=tuple(link.reasons),
                    evidences=tuple(evidences.get(link.id, [])),
                    dominio_compartilhado=domain.is_shared,
                    versao_regra=link.rule_version or "",
                    verificado_em=link.checked_at,
                )
            )
        )
    return rows, companies[-1].cnpj
