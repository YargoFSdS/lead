"""Fila de revisão: linha de `REVIEW_REQUIRED` (spec 08, R20 e R18; plano T8-26)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from app.domain.enums import DecidedBy, DomainLinkKind, DomainSource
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
