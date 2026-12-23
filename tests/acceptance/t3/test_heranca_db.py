"""Herança pela raiz (spec 03, R4, D3-1; plano T3-38; testes `[db]`).

Testes com `run`, `db_session`, `make_company`, `cnpj_factory` e `log_lines`. Domínios e vínculos
de origem são criados direto pelos modelos ORM (só para preparar o banco de teste).
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import (
    DecidedBy,
    DomainLinkKind,
    DomainLinkStatus,
    DomainSource,
    SharedReason,
)
from app.repositories import company_domains as company_domains_repo
from app.repositories.models import CompanyDomainRow, CompanyRow, DomainRow
from app.services.domain_discovery.blocklist import BlockCategory, Blocklist
from app.services.domain_discovery.candidates import inherit_from_root
from app.services.domain_discovery.constants import RULE_VERSION
from tests.conftest import TEST_NOW
from tests.fixtures.cnpj import CnpjFactory

Run = Callable[..., Any]
CompanyMaker = Callable[..., CompanyRow]
NO_BLOCKLIST = Blocklist({})


def _domain(db_session: AsyncSession, run: Run, fqdn: str, *, is_shared: bool = False) -> DomainRow:
    row = DomainRow(
        id=uuid.uuid4(),
        fqdn=fqdn,
        registrable_domain=fqdn,
        is_shared=is_shared,
        shared_reason=SharedReason.MANUAL if is_shared else None,
    )
    db_session.add(row)
    run(db_session.flush())
    return row


def _link(
    db_session: AsyncSession,
    run: Run,
    company: CompanyRow,
    domain: DomainRow,
    *,
    status: DomainLinkStatus = DomainLinkStatus.CONFIRMED,
    kind: DomainLinkKind = DomainLinkKind.WEBSITE,
    decided_by: DecidedBy = DecidedBy.RULE,
    source: DomainSource = DomainSource.INFORMED,
) -> CompanyDomainRow:
    row = CompanyDomainRow(
        id=uuid.uuid4(),
        company_id=company.id,
        domain_id=domain.id,
        kind=kind,
        status=status,
        source=source,
        decided_by=decided_by,
        inherited=False,
        reasons=[],
        created_at=TEST_NOW,
        updated_at=TEST_NOW,
        rule_version=RULE_VERSION if decided_by is DecidedBy.RULE else None,
        checked_at=TEST_NOW,
    )
    db_session.add(row)
    run(db_session.flush())
    return row


def _child_link(
    db_session: AsyncSession,
    run: Run,
    company: CompanyRow,
    domain: DomainRow,
    kind: DomainLinkKind = DomainLinkKind.WEBSITE,
) -> CompanyDomainRow | None:
    return run(company_domains_repo.get_link(db_session, company.id, domain.id, kind))


async def _links_of(session: AsyncSession, company: CompanyRow) -> list[CompanyDomainRow]:
    stmt = select(CompanyDomainRow).where(CompanyDomainRow.company_id == company.id)
    return list((await session.execute(stmt)).scalars().all())


@pytest.fixture
def root_cnpj(cnpj_factory: CnpjFactory) -> str:
    return cnpj_factory.numeric()


@pytest.fixture
def root_pair(
    make_company: CompanyMaker, cnpj_factory: CnpjFactory, root_cnpj: str
) -> tuple[CompanyRow, CompanyRow]:
    """Raiz (matriz) e filial com o mesmo `cnpj_root`."""
    matriz = make_company(name="Matriz Ltda", cnpj=root_cnpj)
    filial = make_company(
        name="Filial Ltda", cnpj=cnpj_factory.numeric(root=root_cnpj[:8], order="0002")
    )
    assert matriz.cnpj_root == filial.cnpj_root
    return matriz, filial


def test_vinculo_confirmado_na_raiz_gera_group_na_filial(
    db_session: AsyncSession, run: Run, root_pair: tuple[CompanyRow, CompanyRow]
) -> None:
    matriz, filial = root_pair
    domain = _domain(db_session, run, "grupo.example")
    _link(db_session, run, matriz, domain)

    herdados = run(inherit_from_root(db_session, filial, blocklist=NO_BLOCKLIST, now=TEST_NOW))

    assert herdados == 1
    link = _child_link(db_session, run, filial, domain)
    assert link is not None
    assert link.status is DomainLinkStatus.CONFIRMED
    assert link.source is DomainSource.GROUP
    assert link.decided_by is DecidedBy.RULE
    assert link.inherited is True
    assert link.confidence is not None
    assert float(link.confidence) == pytest.approx(0.95)
    assert link.reasons == ["INHERITED_FROM_ROOT"]
    assert link.rule_version == RULE_VERSION


@pytest.mark.parametrize("kind", [DomainLinkKind.WEBSITE, DomainLinkKind.EMAIL])
def test_heranca_mantem_o_tipo_do_vinculo_de_origem(
    db_session: AsyncSession,
    run: Run,
    root_pair: tuple[CompanyRow, CompanyRow],
    kind: DomainLinkKind,
) -> None:
    matriz, filial = root_pair
    domain = _domain(db_session, run, "grupo-tipo.example")
    _link(db_session, run, matriz, domain, kind=kind)

    run(inherit_from_root(db_session, filial, blocklist=NO_BLOCKLIST, now=TEST_NOW))

    link = _child_link(db_session, run, filial, domain, kind)
    assert link is not None
    assert link.kind is kind
    assert link.source is DomainSource.GROUP


def test_heranca_nao_liga_evidencia(
    db_session: AsyncSession,
    run: Run,
    root_pair: tuple[CompanyRow, CompanyRow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    matriz, filial = root_pair
    domain = _domain(db_session, run, "sem-evidencia.example")
    _link(db_session, run, matriz, domain)
    chamadas: list[Any] = []

    async def espiao(*args: Any, **kwargs: Any) -> None:
        chamadas.append((args, kwargs))
        raise AssertionError("attach_evidence não deve ser chamado na herança")

    monkeypatch.setattr(company_domains_repo, "attach_evidence", espiao)

    run(inherit_from_root(db_session, filial, blocklist=NO_BLOCKLIST, now=TEST_NOW))

    assert chamadas == []


def test_dois_dominios_confirmados_na_raiz_sao_herdados(
    db_session: AsyncSession, run: Run, root_pair: tuple[CompanyRow, CompanyRow]
) -> None:
    matriz, filial = root_pair
    primeiro = _domain(db_session, run, "dois-a.example")
    segundo = _domain(db_session, run, "dois-b.example")
    _link(db_session, run, matriz, primeiro)
    _link(db_session, run, matriz, segundo)

    herdados = run(inherit_from_root(db_session, filial, blocklist=NO_BLOCKLIST, now=TEST_NOW))

    assert herdados == 2
    assert _child_link(db_session, run, filial, primeiro) is not None
    assert _child_link(db_session, run, filial, segundo) is not None


def test_dominio_compartilhado_na_raiz_nao_e_herdado(
    db_session: AsyncSession, run: Run, root_pair: tuple[CompanyRow, CompanyRow]
) -> None:
    matriz, filial = root_pair
    domain = _domain(db_session, run, "compartilhado.example", is_shared=True)
    _link(db_session, run, matriz, domain)

    herdados = run(inherit_from_root(db_session, filial, blocklist=NO_BLOCKLIST, now=TEST_NOW))

    assert herdados == 0
    assert _child_link(db_session, run, filial, domain) is None


def test_dominio_em_blocklist_na_raiz_nao_e_herdado(
    db_session: AsyncSession, run: Run, root_pair: tuple[CompanyRow, CompanyRow]
) -> None:
    matriz, filial = root_pair
    domain = _domain(db_session, run, "cnpj-agregador.example")
    _link(db_session, run, matriz, domain)
    blocklist = Blocklist({"cnpj-agregador.example": BlockCategory.AGGREGATOR})

    herdados = run(inherit_from_root(db_session, filial, blocklist=blocklist, now=TEST_NOW))

    assert herdados == 0
    assert _child_link(db_session, run, filial, domain) is None


@pytest.mark.parametrize("status", [DomainLinkStatus.REVIEW_REQUIRED, DomainLinkStatus.REJECTED])
def test_raiz_sem_confirmado_nao_herda(
    db_session: AsyncSession,
    run: Run,
    root_pair: tuple[CompanyRow, CompanyRow],
    status: DomainLinkStatus,
) -> None:
    matriz, filial = root_pair
    domain = _domain(db_session, run, f"sem-confirmado-{status.value.lower()}.example")
    _link(db_session, run, matriz, domain, status=status)

    herdados = run(inherit_from_root(db_session, filial, blocklist=NO_BLOCKLIST, now=TEST_NOW))

    assert herdados == 0
    assert _child_link(db_session, run, filial, domain) is None


def test_rodar_duas_vezes_nao_duplica(
    db_session: AsyncSession, run: Run, root_pair: tuple[CompanyRow, CompanyRow]
) -> None:
    matriz, filial = root_pair
    domain = _domain(db_session, run, "repetido.example")
    _link(db_session, run, matriz, domain)

    primeira = run(inherit_from_root(db_session, filial, blocklist=NO_BLOCKLIST, now=TEST_NOW))
    segunda = run(inherit_from_root(db_session, filial, blocklist=NO_BLOCKLIST, now=TEST_NOW))

    assert primeira == 1
    assert segunda == 0
    linhas = run(_links_of(db_session, filial))
    assert len(linhas) == 1


def test_vinculo_rejeitado_por_humano_da_filial_fica_intocado(
    db_session: AsyncSession, run: Run, root_pair: tuple[CompanyRow, CompanyRow]
) -> None:
    matriz, filial = root_pair
    domain = _domain(db_session, run, "rejeitado-humano.example")
    _link(db_session, run, matriz, domain)
    existente = _link(
        db_session,
        run,
        filial,
        domain,
        status=DomainLinkStatus.REJECTED,
        decided_by=DecidedBy.HUMAN,
    )

    herdados = run(inherit_from_root(db_session, filial, blocklist=NO_BLOCKLIST, now=TEST_NOW))

    assert herdados == 0
    link = _child_link(db_session, run, filial, domain)
    assert link is not None
    assert link.id == existente.id
    assert link.status is DomainLinkStatus.REJECTED
    assert link.decided_by is DecidedBy.HUMAN
    assert link.source is DomainSource.INFORMED
    assert link.inherited is False


def test_heranca_registra_log_domain_inherited(
    db_session: AsyncSession,
    run: Run,
    root_pair: tuple[CompanyRow, CompanyRow],
    log_lines: list[str],
) -> None:
    matriz, filial = root_pair
    domain = _domain(db_session, run, "log-heranca.example")
    _link(db_session, run, matriz, domain)

    run(inherit_from_root(db_session, filial, blocklist=NO_BLOCKLIST, now=TEST_NOW))

    eventos = [json.loads(linha) for linha in log_lines]
    inherited = [e for e in eventos if e.get("event") == "domain.inherited"]
    assert len(inherited) == 1
    assert inherited[0]["domain"] == "log-heranca.example"
    assert inherited[0]["company_id"] == str(filial.id)
