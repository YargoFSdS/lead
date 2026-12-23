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
from app.repositories.types import LinkDecision, LinkProposal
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
    velho.checked_at = TEST_NOW - timedelta(days=200)  # rejeição velha: a herança a substitui
    run(db_session.flush())
    run(inherit_from_root(db_session, filial_a, blocklist=NO_BLOCKLIST, now=TEST_NOW))
    run(db_session.refresh(velho))
    assert velho.source is DomainSource.INFORMED
    assert velho.inherited is True
    origem = _get(db_session, run, matriz, domain)
    assert origem is not None
    origem.status = DomainLinkStatus.REJECTED
    run(db_session.flush())

    assert run(inherit_from_root(db_session, filial_b, blocklist=NO_BLOCKLIST, now=TEST_NOW)) == 0


# --- re-revisão de segurança (R4): guarda por domínio, origem fresca, revogação antes da R1 ---

HOST = "grupo-exemplo.example"


def _step_ctx(company_id: Any, step: Step = Step.DOMAIN_FREE, **opts: bool) -> StepContext:
    return StepContext(
        job_id=uuid.uuid4(),
        job_item_id=uuid.uuid4(),
        company_id=company_id,
        step=step,
        options=JobOptions(**opts),
        attempt=1,
    )


def _par(make_company: Any, cnpj_factory: Any, db_session: Any, run: Run) -> tuple[Any, Any]:
    matriz = make_company(
        name="Empresa Exemplo Ltda", cnpj="11222333000181", city="Niterói", state="RJ"
    )
    filial = make_company(
        name="Empresa Exemplo Ltda", cnpj=cnpj_factory.numeric(root="11222333", order="0002")
    )
    for company in (matriz, filial):
        run(
            companies_repo.set_eligibility(
                db_session, company.id, Eligibility.ELIGIBLE, now=TEST_NOW
            )
        )
    return matriz.id, filial.id


def _propose(
    db_session: Any, run: Run, cid: Any, kind: DomainLinkKind, source: DomainSource
) -> None:
    async def go() -> None:
        domain = await domains_repo.get_or_create_domain(db_session, HOST)
        await links_repo.propose_link(
            db_session,
            LinkProposal(company_id=cid, domain_id=domain.id, kind=kind, source=source),
            now=TEST_NOW,
        )

    run(go())


def _snapshot(
    db_session: Any, run: Run, cid: Any
) -> list[tuple[str, str, str, list[str], str | None]]:
    return [
        (
            link.kind.value,
            link.status.value,
            link.source.value,
            list(link.reasons),
            link.rule_version,
        )
        for link in run(links_of(db_session, cid, HOST))
    ]


def _estado(db_session: Any, run: Run, cid: Any) -> Any:
    async def go() -> Any:
        await db_session.flush()
        row = await companies_repo.get_company(db_session, cid)
        await db_session.refresh(row)
        return row.domain_state

    return run(go())


def test_guarda_por_dominio_vale_para_qualquer_tipo(
    db_session: AsyncSession, run: Run, trio: tuple[CompanyRow, CompanyRow, CompanyRow]
) -> None:
    """Q1: a matriz rejeitou o domínio como WEBSITE; herdar o mesmo domínio como EMAIL é eco."""
    matriz, filial, _ = trio
    domain = _domain(db_session, run, "eco-entre-tipos.example")
    _link(db_session, run, filial, domain, kind=DomainLinkKind.EMAIL)
    propria = _link(db_session, run, matriz, domain, status=DomainLinkStatus.REJECTED)
    propria.rule_version = RULE_VERSION
    propria.checked_at = TEST_NOW - timedelta(days=1)
    run(db_session.flush())

    herdados = run(inherit_from_root(db_session, matriz, blocklist=NO_BLOCKLIST, now=TEST_NOW))

    assert herdados == 0
    assert run(links_repo.get_link(db_session, matriz.id, domain.id, DomainLinkKind.EMAIL)) is None


@pytest.mark.parametrize(
    ("campo", "valor"),
    [
        ("checked_at", TEST_NOW - timedelta(days=91)),
        ("rule_version", "regra-antiga"),
        ("decided_by", DecidedBy.LLM),
    ],
)
def test_origem_velha_de_outra_regra_ou_de_llm_nao_serve(
    db_session: AsyncSession,
    run: Run,
    trio: tuple[CompanyRow, CompanyRow, CompanyRow],
    campo: str,
    valor: Any,
) -> None:
    matriz, filial, _ = trio
    domain = _domain(db_session, run, f"origem-ruim-{campo}.example".replace("_", "-"))
    origem = _link(db_session, run, matriz, domain)
    setattr(origem, campo, valor)
    run(db_session.flush())

    herdados = run(inherit_from_root(db_session, filial, blocklist=NO_BLOCKLIST, now=TEST_NOW))

    assert herdados == 0
    assert _get(db_session, run, filial, domain) is None


def test_origem_decidida_por_humano_serve_sem_versao_de_regra(
    db_session: AsyncSession, run: Run, trio: tuple[CompanyRow, CompanyRow, CompanyRow]
) -> None:
    matriz, filial, _ = trio
    domain = _domain(db_session, run, "origem-humana.example")
    origem = _link(db_session, run, matriz, domain, decided_by=DecidedBy.HUMAN)
    origem.checked_at = TEST_NOW - timedelta(days=400)
    run(db_session.flush())

    assert run(inherit_from_root(db_session, filial, blocklist=NO_BLOCKLIST, now=TEST_NOW)) == 1


def test_origem_que_envelhece_revoga_a_heranca(
    db_session: AsyncSession, run: Run, trio: tuple[CompanyRow, CompanyRow, CompanyRow]
) -> None:
    matriz, filial, _ = trio
    domain = _domain(db_session, run, "origem-envelhece.example")
    _link(db_session, run, matriz, domain)
    run(inherit_from_root(db_session, filial, blocklist=NO_BLOCKLIST, now=TEST_NOW))

    later = TEST_NOW + timedelta(days=91)
    run(inherit_from_root(db_session, filial, blocklist=NO_BLOCKLIST, now=later))

    link = _get(db_session, run, filial, domain)
    assert link is not None
    assert link.status is DomainLinkStatus.REVIEW_REQUIRED
    assert list(link.reasons) == ["INHERITANCE_REVOKED"]


def test_q1_eco_entre_tipos_no_handler(
    make_company: Any,
    cnpj_factory: Any,
    handlers: Any,
    db_session: Any,
    run: Run,
    fakes: Any,
    clock: Any,
) -> None:
    mid, fid = _par(make_company, cnpj_factory, db_session, run)
    _propose(db_session, run, mid, DomainLinkKind.WEBSITE, DomainSource.INFORMED)
    _propose(db_session, run, fid, DomainLinkKind.EMAIL, DomainSource.IMPORT_EMAIL)
    free = handlers[Step.DOMAIN_FREE]
    register_site(fakes.fetcher, HOST, "so_nome")
    run(free.handle(_step_ctx(mid)))
    run(free.handle(_step_ctx(fid)))
    clock.advance(timedelta(days=91))
    register_site(fakes.fetcher, HOST, "com_cnpj_outra_raiz")

    result = run(free.handle(_step_ctx(mid)))

    por_tipo = {k: s for k, s, _, _, _ in _snapshot(db_session, run, mid)}
    assert por_tipo["WEBSITE"] == "REJECTED"
    assert por_tipo.get("EMAIL") != "CONFIRMED"
    assert result.next_step is not Step.CONTACTS


def _filial_herda_e_matriz_rejeita(
    make_company: Any,
    cnpj_factory: Any,
    handlers: Any,
    db_session: Any,
    run: Run,
    fakes: Any,
    clock: Any,
) -> tuple[Any, Any]:
    mid, fid = _par(make_company, cnpj_factory, db_session, run)
    _propose(db_session, run, mid, DomainLinkKind.WEBSITE, DomainSource.INFORMED)
    free = handlers[Step.DOMAIN_FREE]
    register_site(fakes.fetcher, HOST, "so_nome")
    run(free.handle(_step_ctx(mid)))
    clock.advance(timedelta(days=60))
    run(free.handle(_step_ctx(fid)))
    assert _snapshot(db_session, run, fid)[0][1] == "CONFIRMED"
    clock.advance(timedelta(days=31))  # dia 91: o domínio trocou de dono e a matriz rejeita
    register_site(fakes.fetcher, HOST, "com_cnpj_outra_raiz")
    run(free.handle(_step_ctx(mid)))
    assert _snapshot(db_session, run, mid)[0][1] == "REJECTED"
    return mid, fid


def test_q2_revogacao_roda_antes_do_pulo_da_r1_no_free(
    make_company: Any,
    cnpj_factory: Any,
    handlers: Any,
    db_session: Any,
    run: Run,
    fakes: Any,
    clock: Any,
    log_lines: list[str],
) -> None:
    _, fid = _filial_herda_e_matriz_rejeita(
        make_company, cnpj_factory, handlers, db_session, run, fakes, clock
    )

    result = run(handlers[Step.DOMAIN_FREE].handle(_step_ctx(fid)))

    assert [e for e in log_lines if "inheritance_revoked" in e]
    link = _snapshot(db_session, run, fid)[0]
    assert link[1] != "CONFIRMED"
    assert "INHERITED_FROM_ROOT" not in link[3]
    assert result.outcome.value != "SKIPPED"
    assert result.next_step is not Step.CONTACTS


def test_q2_revogacao_roda_antes_da_precondicao_no_paid(
    make_company: Any,
    cnpj_factory: Any,
    handlers: Any,
    db_session: Any,
    run: Run,
    fakes: Any,
    clock: Any,
    log_lines: list[str],
) -> None:
    _, fid = _filial_herda_e_matriz_rejeita(
        make_company, cnpj_factory, handlers, db_session, run, fakes, clock
    )

    result = run(
        handlers[Step.DOMAIN_PAID].handle(
            _step_ctx(fid, Step.DOMAIN_PAID, search_enabled=True, llm_enabled=True)
        )
    )

    assert [e for e in log_lines if "inheritance_revoked" in e]
    assert _snapshot(db_session, run, fid)[0][1] != "CONFIRMED"
    assert _estado(db_session, run, fid).value != "CONFIRMED"
    assert result.next_step is not Step.CONTACTS


def test_q3_revogado_e_reavaliado_pela_regra_no_mesmo_run_pagina_com_outro_cnpj(
    make_company: Any,
    cnpj_factory: Any,
    handlers: Any,
    db_session: Any,
    run: Run,
    fakes: Any,
    clock: Any,
) -> None:
    _, fid = _filial_herda_e_matriz_rejeita(
        make_company, cnpj_factory, handlers, db_session, run, fakes, clock
    )

    run(handlers[Step.DOMAIN_FREE].handle(_step_ctx(fid)))

    _, status, source, reasons, version = _snapshot(db_session, run, fid)[0]
    assert (status, source) == ("REJECTED", "GROUP")  # a fonte nunca sobe nem vira origem
    assert "CNPJ_OTHER_ROOT" in reasons
    assert version == RULE_VERSION  # decidido pela regra: não fica travado


def test_q3_revogado_com_pagina_neutra_fica_decidido_pela_regra_nao_travado(
    make_company: Any,
    cnpj_factory: Any,
    handlers: Any,
    db_session: Any,
    run: Run,
    fakes: Any,
    clock: Any,
) -> None:
    _, fid = _filial_herda_e_matriz_rejeita(
        make_company, cnpj_factory, handlers, db_session, run, fakes, clock
    )
    register_site(fakes.fetcher, HOST, "so_nome")  # a página não prova nem refuta o CNPJ

    run(handlers[Step.DOMAIN_FREE].handle(_step_ctx(fid)))

    _, status, source, reasons, version = _snapshot(db_session, run, fid)[0]
    assert status in ("REVIEW_REQUIRED", "REJECTED")
    assert reasons != ["INHERITANCE_REVOKED"]
    assert version == RULE_VERSION
    assert source == "GROUP"
    assert status != "CONFIRMED"  # sem origem forte, só o nome não confirma


def test_q4_paid_passo3_nao_ecoa(
    make_company: Any,
    cnpj_factory: Any,
    handlers: Any,
    db_session: Any,
    run: Run,
    fakes: Any,
    clock: Any,
) -> None:
    mid, fid = _par(make_company, cnpj_factory, db_session, run)
    _propose(db_session, run, mid, DomainLinkKind.WEBSITE, DomainSource.INFORMED)
    free, paid = handlers[Step.DOMAIN_FREE], handlers[Step.DOMAIN_PAID]
    register_site(fakes.fetcher, HOST, "so_nome")
    run(free.handle(_step_ctx(mid)))
    run(free.handle(_step_ctx(fid)))
    clock.advance(timedelta(days=91))
    register_site(fakes.fetcher, HOST, "com_cnpj_outra_raiz")
    opts = {"search_enabled": True, "llm_enabled": True}
    run(free.handle(_step_ctx(mid)))
    run(paid.handle(_step_ctx(mid, Step.DOMAIN_PAID, **opts)))
    assert _snapshot(db_session, run, mid)[0][1] == "REJECTED"

    run(free.handle(_step_ctx(fid)))
    assert _snapshot(db_session, run, fid)[0][1] != "CONFIRMED"
    run(paid.handle(_step_ctx(mid, Step.DOMAIN_PAID, **opts)))

    assert _snapshot(db_session, run, mid)[0][1] == "REJECTED"


# --- rodada 4: rejeição humana vale sem frescor; revogado nunca fica travado ---


def test_v1_rejeicao_humana_em_um_tipo_bloqueia_heranca_de_qualquer_tipo(
    make_company: Any,
    cnpj_factory: Any,
    handlers: Any,
    db_session: Any,
    run: Run,
    fakes: Any,
) -> None:
    mid, fid = _par(make_company, cnpj_factory, db_session, run)
    _propose(db_session, run, mid, DomainLinkKind.EMAIL, DomainSource.IMPORT_EMAIL)
    _propose(db_session, run, fid, DomainLinkKind.WEBSITE, DomainSource.INFORMED)

    async def reject() -> bool:
        domain = await domains_repo.get_or_create_domain(db_session, HOST)
        return await links_repo.decide_link(
            db_session,
            LinkDecision(
                company_id=fid,
                domain_id=domain.id,
                kind=DomainLinkKind.WEBSITE,
                source=DomainSource.INFORMED,
                status=DomainLinkStatus.REJECTED,
                decided_by=DecidedBy.HUMAN,
                inherited=False,
                rule_version="manual-v1",
                confidence=None,
                reasons=("MANUAL_REVIEW",),
            ),
            now=TEST_NOW,
        )

    assert run(reject())
    free = handlers[Step.DOMAIN_FREE]
    register_site(fakes.fetcher, HOST, "so_nome")
    run(free.handle(_step_ctx(mid)))

    result = run(free.handle(_step_ctx(fid)))

    por_tipo = {k: s for k, s, _, _, _ in _snapshot(db_session, run, fid)}
    assert por_tipo == {"WEBSITE": "REJECTED"}
    assert result.next_step is not Step.CONTACTS


def test_v3_revogado_com_site_fora_do_ar_nao_fica_travado(
    make_company: Any,
    cnpj_factory: Any,
    handlers: Any,
    db_session: Any,
    run: Run,
    fakes: Any,
    clock: Any,
) -> None:
    _, fid = _filial_herda_e_matriz_rejeita(
        make_company, cnpj_factory, handlers, db_session, run, fakes, clock
    )
    fakes.fetcher.reset()  # tudo 404

    run(handlers[Step.DOMAIN_FREE].handle(_step_ctx(fid)))

    _, status, _, reasons, version = _snapshot(db_session, run, fid)[0]
    assert status == "REJECTED"
    assert reasons != ["INHERITANCE_REVOKED"]
    assert version == RULE_VERSION
    free, paid = handlers[Step.DOMAIN_FREE], handlers[Step.DOMAIN_PAID]
    register_site(fakes.fetcher, HOST, "com_cnpj_outra_raiz")
    for _ in range(3):
        clock.advance(timedelta(days=91))
        run(free.handle(_step_ctx(fid)))
        run(paid.handle(_step_ctx(fid, Step.DOMAIN_PAID, search_enabled=True, llm_enabled=True)))
    assert _snapshot(db_session, run, fid)[0][1] == "REJECTED"


def test_v4_revogado_so_no_paid_e_reavaliado_na_proxima_rodada_free(
    make_company: Any,
    cnpj_factory: Any,
    handlers: Any,
    db_session: Any,
    run: Run,
    fakes: Any,
    clock: Any,
) -> None:
    _, fid = _filial_herda_e_matriz_rejeita(
        make_company, cnpj_factory, handlers, db_session, run, fakes, clock
    )
    free, paid = handlers[Step.DOMAIN_FREE], handlers[Step.DOMAIN_PAID]
    run(paid.handle(_step_ctx(fid, Step.DOMAIN_PAID, search_enabled=True, llm_enabled=True)))
    assert _snapshot(db_session, run, fid)[0][3] == ["INHERITANCE_REVOKED"]

    clock.advance(timedelta(days=1))
    run(free.handle(_step_ctx(fid)))

    _, status, _, reasons, version = _snapshot(db_session, run, fid)[0]
    assert status == "REJECTED"
    assert "CNPJ_OTHER_ROOT" in reasons
    assert version == RULE_VERSION
