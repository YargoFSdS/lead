"""Domínio compartilhado por limiar de raízes no banco (spec 03, R26, R27; plano T3-25).

Testes `[db]` com `run`, `db_session` e `make_company`. Domínio e vínculos são criados
direto pelos modelos ORM (só para preparar o banco de teste).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import (
    DecidedBy,
    DomainLinkKind,
    DomainLinkStatus,
    DomainSource,
    SharedReason,
)
from app.repositories.models import CompanyDomainRow, CompanyRow, DomainRow
from app.services.domain_discovery.shared_domains import apply_root_threshold
from tests.conftest import TEST_NOW
from tests.fixtures.cnpj import CnpjFactory

LIMIAR = 5
FQDN = "grupo.example"


def _domain(db_session: AsyncSession, run: Callable[..., Any]) -> DomainRow:
    row = DomainRow(
        id=uuid.uuid4(),
        fqdn=FQDN,
        registrable_domain=FQDN,
        is_shared=False,
        shared_reason=None,
    )
    db_session.add(row)
    run(db_session.flush())
    return row


def _link(
    db_session: AsyncSession,
    run: Callable[..., Any],
    company: CompanyRow,
    domain: DomainRow,
    *,
    status: DomainLinkStatus = DomainLinkStatus.CONFIRMED,
) -> None:
    db_session.add(
        CompanyDomainRow(
            id=uuid.uuid4(),
            company_id=company.id,
            domain_id=domain.id,
            kind=DomainLinkKind.WEBSITE,
            status=status,
            source=DomainSource.INFORMED,
            decided_by=DecidedBy.HUMAN,
            inherited=False,
            created_at=TEST_NOW,
            updated_at=TEST_NOW,
        )
    )
    run(db_session.flush())


def _is_shared(db_session: AsyncSession, run: Callable[..., Any], domain: DomainRow) -> bool:
    return bool(
        run(db_session.scalar(select(DomainRow.is_shared).where(DomainRow.id == domain.id)))
    )


def _companies_with_roots(
    make_company: Callable[..., CompanyRow], cnpj_factory: CnpjFactory, quantidade: int
) -> list[CompanyRow]:
    return [
        make_company(name=f"Empresa {i}", cnpj=cnpj_factory.numeric()) for i in range(quantidade)
    ]


def test_cinco_raizes_com_limiar_cinco_nao_marca(
    db_session: AsyncSession,
    run: Callable[..., Any],
    make_company: Callable[..., CompanyRow],
    cnpj_factory: CnpjFactory,
) -> None:
    domain = _domain(db_session, run)
    for company in _companies_with_roots(make_company, cnpj_factory, 5):
        _link(db_session, run, company, domain)

    marcou = run(apply_root_threshold(db_session, domain.id, threshold=LIMIAR, now=TEST_NOW))

    assert marcou is False
    assert _is_shared(db_session, run, domain) is False


def test_seis_raizes_com_limiar_cinco_marca_com_link_root_count(
    db_session: AsyncSession,
    run: Callable[..., Any],
    make_company: Callable[..., CompanyRow],
    cnpj_factory: CnpjFactory,
) -> None:
    domain = _domain(db_session, run)
    for company in _companies_with_roots(make_company, cnpj_factory, 6):
        _link(db_session, run, company, domain)

    marcou = run(apply_root_threshold(db_session, domain.id, threshold=LIMIAR, now=TEST_NOW))

    assert marcou is True
    assert _is_shared(db_session, run, domain) is True
    reason = run(
        db_session.scalar(select(DomainRow.shared_reason).where(DomainRow.id == domain.id))
    )
    assert reason == SharedReason.LINK_ROOT_COUNT


def test_duas_empresas_da_mesma_raiz_contam_uma_vez(
    db_session: AsyncSession,
    run: Callable[..., Any],
    make_company: Callable[..., CompanyRow],
    cnpj_factory: CnpjFactory,
) -> None:
    domain = _domain(db_session, run)
    matriz = cnpj_factory.numeric()
    filial = cnpj_factory.branch_of(matriz)
    _link(db_session, run, make_company(name="Matriz", cnpj=matriz), domain)
    _link(db_session, run, make_company(name="Filial", cnpj=filial), domain)
    for company in _companies_with_roots(make_company, cnpj_factory, 3):
        _link(db_session, run, company, domain)

    marcou = run(apply_root_threshold(db_session, domain.id, threshold=LIMIAR, now=TEST_NOW))

    assert marcou is False
    assert _is_shared(db_session, run, domain) is False


def test_vinculo_rejeitado_nao_conta(
    db_session: AsyncSession,
    run: Callable[..., Any],
    make_company: Callable[..., CompanyRow],
    cnpj_factory: CnpjFactory,
) -> None:
    domain = _domain(db_session, run)
    for company in _companies_with_roots(make_company, cnpj_factory, 5):
        _link(db_session, run, company, domain)
    _link(
        db_session,
        run,
        make_company(name="Rejeitada", cnpj=cnpj_factory.numeric()),
        domain,
        status=DomainLinkStatus.REJECTED,
    )

    marcou = run(apply_root_threshold(db_session, domain.id, threshold=LIMIAR, now=TEST_NOW))

    assert marcou is False
    assert _is_shared(db_session, run, domain) is False
