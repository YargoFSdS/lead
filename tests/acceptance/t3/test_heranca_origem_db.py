"""Herança só de origem original (spec 03, R4, decisão do dono 2026-12-23; testes `[db]`)."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import (
    DecidedBy,
    DomainLinkKind,
    DomainLinkStatus,
    DomainSource,
    Eligibility,
    Step,
)
from app.domain.models import JobOptions, StepContext
from app.repositories import companies as companies_repo
from app.repositories import company_domains as links_repo
from app.repositories import domains as domains_repo
from app.repositories.models import CompanyDomainRow, CompanyRow
from app.repositories.types import LinkProposal
from app.services.domain_discovery.blocklist import Blocklist
from app.services.domain_discovery.candidates import inherit_from_root
from app.services.domain_discovery.constants import RULE_VERSION
from tests.acceptance.t3.test_heranca_db import _domain, _link
from tests.conftest import TEST_NOW
from tests.fixtures.cnpj import CnpjFactory
from tests.fixtures.t3.banco import links_of
from tests.fixtures.t3.sites import register_site

Run = Callable[..., Any]
NO_BLOCKLIST = Blocklist({})


@pytest.fixture
def trio(
    make_company: Callable[..., CompanyRow], cnpj_factory: CnpjFactory
) -> tuple[CompanyRow, CompanyRow, CompanyRow]:
    root = cnpj_factory.numeric()
    return (
        make_company(name="Matriz Ltda", cnpj=root),
        make_company(name="Filial A Ltda", cnpj=cnpj_factory.numeric(root=root[:8], order="0002")),
        make_company(name="Filial B Ltda", cnpj=cnpj_factory.numeric(root=root[:8], order="0003")),
    )


def _get(db: AsyncSession, run: Run, company: CompanyRow, domain: Any) -> CompanyDomainRow | None:
    return run(links_repo.get_link(db, company.id, domain.id, DomainLinkKind.WEBSITE))


def _ctx(company_id: Any) -> StepContext:
    return StepContext(
        job_id=uuid.uuid4(),
        job_item_id=uuid.uuid4(),
        company_id=company_id,
        step=Step.DOMAIN_FREE,
        options=JobOptions(),
        attempt=1,
    )


def test_eco_matriz_rejeitada_nao_volta_confirmada_pela_filial(
    make_company: Any,
    cnpj_factory: Any,
    handlers: Any,
    db_session: Any,
    run: Run,
    fakes: Any,
    clock: Any,
    log_lines: Any,
) -> None:
    host = "grupo-exemplo.example"
    matriz = make_company(
        name="Empresa Exemplo Ltda", cnpj="11222333000181", city="Niterói", state="RJ"
    )
    filial = make_company(
        name="Empresa Exemplo Ltda", cnpj=cnpj_factory.numeric(root="11222333", order="0002")
    )
    for c in (matriz, filial):
        run(companies_repo.set_eligibility(db_session, c.id, Eligibility.ELIGIBLE, now=TEST_NOW))

    async def _informed() -> None:
        d = await domains_repo.get_or_create_domain(db_session, host)
        await links_repo.propose_link(
            db_session,
            LinkProposal(
                company_id=matriz.id,
                domain_id=d.id,
                kind=DomainLinkKind.WEBSITE,
                source=DomainSource.INFORMED,
            ),
            now=TEST_NOW,
        )

    run(_informed())
    mid, fid = matriz.id, filial.id
    handler = handlers[Step.DOMAIN_FREE]

    def status(cid: Any) -> list[tuple[str, list[str]]]:
        return [(x.status.value, list(x.reasons)) for x in run(links_of(db_session, cid, host))]

    register_site(fakes.fetcher, host, "so_nome")
    run(handler.handle(_ctx(mid)))
    run(handler.handle(_ctx(fid)))
    assert status(mid)[0][0] == "CONFIRMED"
    assert status(fid)[0][0] == "CONFIRMED"

    clock.advance(timedelta(days=91))
    register_site(fakes.fetcher, host, "com_cnpj_outra_raiz")
    run(handler.handle(_ctx(mid)))

    assert status(mid)[0][0] == "REJECTED"
    assert "CNPJ_OTHER_ROOT" in status(mid)[0][1]
    eventos = [json.loads(linha) for linha in log_lines]
    assert not [e for e in eventos if e.get("event") == "domain.inherited"][1:]


def test_filial_com_rejeicao_propria_fresca_nao_vira_confirmada(
    db_session: AsyncSession, run: Run, trio: tuple[CompanyRow, CompanyRow, CompanyRow]
) -> None:
    matriz, filial, _ = trio
    domain = _domain(db_session, run, "rejeicao-propria.example")
    _link(db_session, run, matriz, domain)
    propria = _link(
        db_session,
        run,
        filial,
        domain,
        status=DomainLinkStatus.REJECTED,
        source=DomainSource.SEARCH,
    )
    propria.rule_version = RULE_VERSION
    propria.checked_at = TEST_NOW - timedelta(days=1)
    run(db_session.flush())

    herdados = run(inherit_from_root(db_session, filial, blocklist=NO_BLOCKLIST, now=TEST_NOW))

    assert herdados == 0
    link = _get(db_session, run, filial, domain)
    assert link is not None
    assert link.status is DomainLinkStatus.REJECTED
    assert link.inherited is False


def test_filial_com_review_proprio_fresco_nao_vira_confirmada(
    db_session: AsyncSession, run: Run, trio: tuple[CompanyRow, CompanyRow, CompanyRow]
) -> None:
    matriz, filial, _ = trio
    domain = _domain(db_session, run, "review-proprio.example")
    _link(db_session, run, matriz, domain)
    propria = _link(
        db_session,
        run,
        filial,
        domain,
        status=DomainLinkStatus.REVIEW_REQUIRED,
        source=DomainSource.HEURISTIC,
    )
    propria.rule_version = RULE_VERSION
    propria.checked_at = TEST_NOW - timedelta(days=1)
    run(db_session.flush())

    assert run(inherit_from_root(db_session, filial, blocklist=NO_BLOCKLIST, now=TEST_NOW)) == 0
    link = _get(db_session, run, filial, domain)
    assert link is not None
    assert link.status is DomainLinkStatus.REVIEW_REQUIRED


def test_rejeicao_propria_velha_pode_ser_substituida_pela_heranca(
    db_session: AsyncSession, run: Run, trio: tuple[CompanyRow, CompanyRow, CompanyRow]
) -> None:
    matriz, filial, _ = trio
    domain = _domain(db_session, run, "rejeicao-velha.example")
    _link(db_session, run, matriz, domain)
    propria = _link(
        db_session,
        run,
        filial,
        domain,
        status=DomainLinkStatus.REJECTED,
        source=DomainSource.SEARCH,
    )
    propria.rule_version = RULE_VERSION
    propria.checked_at = TEST_NOW - timedelta(days=200)
    run(db_session.flush())

    assert run(inherit_from_root(db_session, filial, blocklist=NO_BLOCKLIST, now=TEST_NOW)) == 1


def test_vinculo_herdado_nao_serve_de_origem(
    db_session: AsyncSession, run: Run, trio: tuple[CompanyRow, CompanyRow, CompanyRow]
) -> None:
    matriz, filial_a, filial_b = trio
    domain = _domain(db_session, run, "so-herdado.example")
    _link(db_session, run, matriz, domain)
    assert run(inherit_from_root(db_session, filial_a, blocklist=NO_BLOCKLIST, now=TEST_NOW)) == 1
    origem = _get(db_session, run, matriz, domain)
    assert origem is not None
    origem.status = DomainLinkStatus.REJECTED  # a matriz perdeu o domínio

    herdados = run(inherit_from_root(db_session, filial_b, blocklist=NO_BLOCKLIST, now=TEST_NOW))

    assert herdados == 0
    assert _get(db_session, run, filial_b, domain) is None


def test_origem_perdida_revoga_heranca_com_motivo_e_log(
    db_session: AsyncSession,
    run: Run,
    trio: tuple[CompanyRow, CompanyRow, CompanyRow],
    log_lines: list[str],
) -> None:
    matriz, filial, _ = trio
    domain = _domain(db_session, run, "origem-perdida.example")
    origem = _link(db_session, run, matriz, domain)
    run(inherit_from_root(db_session, filial, blocklist=NO_BLOCKLIST, now=TEST_NOW))
    origem.status = DomainLinkStatus.REJECTED
    run(db_session.flush())

    herdados = run(inherit_from_root(db_session, filial, blocklist=NO_BLOCKLIST, now=TEST_NOW))

    assert herdados == 0
    link = _get(db_session, run, filial, domain)
    assert link is not None
    assert link.status is DomainLinkStatus.REVIEW_REQUIRED
    assert link.decided_by is DecidedBy.RULE
    assert link.inherited is False
    assert list(link.reasons) == ["INHERITANCE_REVOKED"]
    assert link.rule_version != RULE_VERSION  # não fresco: a avaliação própria roda de novo
    eventos = [json.loads(x) for x in log_lines if "inheritance_revoked" in x]
    assert len(eventos) == 1
    assert eventos[0]["company_id"] == str(filial.id)
    assert eventos[0]["domain_id"] == str(domain.id)
    assert eventos[0]["fqdn"] == "origem-perdida.example"


def test_origem_viva_nao_revoga_e_caminho_feliz_continua(
    db_session: AsyncSession, run: Run, trio: tuple[CompanyRow, CompanyRow, CompanyRow]
) -> None:
    matriz, filial, _ = trio
    domain = _domain(db_session, run, "origem-viva.example")
    _link(db_session, run, matriz, domain)

    assert run(inherit_from_root(db_session, filial, blocklist=NO_BLOCKLIST, now=TEST_NOW)) == 1
    assert run(inherit_from_root(db_session, filial, blocklist=NO_BLOCKLIST, now=TEST_NOW)) == 0
    link = _get(db_session, run, filial, domain)
    assert link is not None
    assert link.status is DomainLinkStatus.CONFIRMED
    assert link.source is DomainSource.GROUP
    assert link.inherited is True
    assert list(link.reasons) == ["INHERITED_FROM_ROOT"]


def test_grant_false_so_revoga(
    db_session: AsyncSession, run: Run, trio: tuple[CompanyRow, CompanyRow, CompanyRow]
) -> None:
    matriz, filial, _ = trio
    domain = _domain(db_session, run, "so-revoga.example")
    _link(db_session, run, matriz, domain)

    herdados = run(
        inherit_from_root(db_session, filial, blocklist=NO_BLOCKLIST, now=TEST_NOW, grant=False)
    )

    assert herdados == 0
    assert _get(db_session, run, filial, domain) is None


def test_vinculo_proprio_sobrescrito_pela_heranca_nao_serve_de_origem(
    db_session: AsyncSession, run: Run, trio: tuple[CompanyRow, CompanyRow, CompanyRow]
) -> None:
    matriz, filial_a, filial_b = trio
    domain = _domain(db_session, run, "fonte-forte-herdada.example")
    _link(db_session, run, matriz, domain)
    # A filial A tinha vínculo INFORMED velho; a herança o confirma e a fonte forte permanece.
    velho = _link(db_session, run, filial_a, domain, status=DomainLinkStatus.REJECTED)
    run(inherit_from_root(db_session, filial_a, blocklist=NO_BLOCKLIST, now=TEST_NOW))
    run(db_session.refresh(velho))
    assert velho.source is DomainSource.INFORMED
    assert velho.inherited is True
    origem = _get(db_session, run, matriz, domain)
    assert origem is not None
    origem.status = DomainLinkStatus.REJECTED
    run(db_session.flush())

    assert run(inherit_from_root(db_session, filial_b, blocklist=NO_BLOCKLIST, now=TEST_NOW)) == 0
