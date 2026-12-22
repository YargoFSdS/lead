"""Estimativa de job (spec 07, R17 e R18; plano T7-26).

Testes com banco: os dados são criados com `make_company` no `db_session` e a estimativa lê pela
mesma transação. A estimativa nunca grava: os testes conferem as contagens antes e depois.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import TariffNotFoundError
from app.core.hashing import value_hash
from app.core.settings import Settings
from app.core.tariffs import Tariffs, load_tariffs
from app.domain.deps import Deps
from app.domain.enums import (
    CompanyDomainState,
    ContactOrigin,
    ContactType,
    DecidedBy,
    DomainLinkKind,
    DomainLinkStatus,
    DomainSource,
    Eligibility,
    EmailCheckStatus,
    Step,
    SuppressionReason,
)
from app.domain.models import JobEstimate, JobOptions
from app.repositories import companies as companies_repo
from app.repositories import contacts as contacts_repo
from app.repositories import domains as domains_repo
from app.repositories.models import (
    CompanyDomainRow,
    CompanyRow,
    JobItemRow,
    JobRow,
    ProviderUsageRow,
    SuppressionRow,
)
from app.repositories.types import ContactCheckUpsert, ContactUpsert
from app.worker.estimate import estimate_job
from tests.acceptance.conftest import TEST_PEPPER
from tests.conftest import TEST_DATABASE_URL, TEST_NOW
from tests.fixtures.cnpj import CnpjFactory

Run = Callable[[Awaitable[Any]], Any]
MakeCompany = Callable[..., CompanyRow]

E = Eligibility
D = CompanyDomainState
SEM_PASSADA = CompanyDomainState.PENDING

TARIFAS_PADRAO: dict[tuple[str, str], str] = {
    ("brave", "search"): "0.0050",
    ("openai", "match"): "0.0010",
    ("millionverifier", "verify"): "0.0039",
}


def _settings(**campos: Any) -> Settings:
    base: dict[str, Any] = {
        "_env_file": None,
        "app_env": "test",
        "database_url": TEST_DATABASE_URL,
        "crawler_user_agent": "LeadIntelligenceBR-Test/0.1",
        "search_provider": "brave",
        "brave_api_key": "chave-ficticia",
        "llm_provider": "openai",
        "llm_model": "modelo-ficticio",
        "openai_api_key": "chave-ficticia",
        "email_verifier_provider": "millionverifier",
        "millionverifier_api_key": "chave-ficticia",
        "allow_paid_providers": True,
    }
    return Settings(**{**base, **campos})


def _tarifas(tmp_path: Path, precos: dict[tuple[str, str], str]) -> Tariffs:
    blocos = "".join(
        f'\n[[tariff]]\nprovider = "{provedor}"\noperation = "{operacao}"\n'
        f'unit = "request"\nusd_per_unit = "{preco}"\nvalid_from = "2026-01-01"\n'
        for (provedor, operacao), preco in precos.items()
    )
    caminho = tmp_path / "tariffs.toml"
    caminho.write_text("version = 1\n" + blocos, encoding="utf-8")
    return load_tariffs(caminho)


def _deps(deps: Deps, *, settings: Settings | None = None, tariffs: Tariffs | None = None) -> Deps:
    return replace(
        deps,
        settings=settings or _settings(),
        tariffs=tariffs if tariffs is not None else deps.tariffs,
    )


def _empresa(
    make_company: MakeCompany,
    run: Run,
    db_session: AsyncSession,
    *,
    elegibilidade: Eligibility,
    dominio: CompanyDomainState,
    cnpj: str | None = None,
) -> CompanyRow:
    row = make_company(cnpj=cnpj)
    run(companies_repo.set_eligibility(db_session, row.id, elegibilidade, now=TEST_NOW))
    run(companies_repo.set_domain_state(db_session, row.id, dominio, now=TEST_NOW))
    return row


def _lote_do_contexto(make_company: MakeCompany, run: Run, db_session: AsyncSession) -> UUID:
    """4 FREE_EXHAUSTED, 2 REVIEW_REQUIRED, 3 CONFIRMED, 5 INELIGIBLE, 1 NOT_IN_REGISTRY."""
    grupos: list[tuple[int, Eligibility, CompanyDomainState]] = [
        (4, E.ELIGIBLE, D.FREE_EXHAUSTED),
        (2, E.ELIGIBLE, D.REVIEW_REQUIRED),
        (3, E.ELIGIBLE, D.CONFIRMED),
        (5, E.INELIGIBLE, SEM_PASSADA),
        (1, E.NOT_IN_REGISTRY, SEM_PASSADA),
    ]
    import_id: UUID | None = None
    for quantidade, elegibilidade, dominio in grupos:
        for _ in range(quantidade):
            row = _empresa(
                make_company, run, db_session, elegibilidade=elegibilidade, dominio=dominio
            )
            import_id = import_id or row.import_id
    assert import_id is not None
    return import_id


def _estima(
    deps: Deps,
    run: Run,
    import_id: UUID,
    *,
    max_companies: int | None = None,
    busca: bool = False,
    ia: bool = False,
    verificacao: bool = False,
) -> JobEstimate:
    opcoes = JobOptions(
        search_enabled=busca, llm_enabled=ia, email_verification_enabled=verificacao
    )
    result: JobEstimate = run(
        estimate_job(deps, import_id=import_id, max_companies=max_companies, options=opcoes)
    )
    return result


def _contagens_de_escrita(db_session: AsyncSession, run: Run) -> tuple[int, int, int]:
    def conta(tabela: Any) -> int:
        valor: int = run(db_session.scalar(select(func.count()).select_from(tabela)))
        return valor

    return conta(JobRow), conta(JobItemRow), conta(ProviderUsageRow)


# --- R17: lote do Contexto do estimativa.feature -------------------------------------------


def test_lote_do_contexto_com_todas_as_opcoes_conta_15_empresas_e_6_passos_pagos(
    deps: Deps, make_company: MakeCompany, run: Run, db_session: AsyncSession
) -> None:
    import_id = _lote_do_contexto(make_company, run, db_session)
    estimativa = _estima(_deps(deps), run, import_id, busca=True, ia=True, verificacao=True)
    assert estimativa.companies == 15
    assert estimativa.by_step[Step.DOMAIN_PAID] == 6
    assert estimativa.estimated_cost_usd["search"] == Decimal("0.02")
    assert estimativa.estimated_cost_usd["llm"] == Decimal("0.01")


def test_so_ia_conta_so_as_empresas_em_revisao_e_custa_zero_centavos(
    deps: Deps, make_company: MakeCompany, run: Run, db_session: AsyncSession
) -> None:
    import_id = _lote_do_contexto(make_company, run, db_session)
    estimativa = _estima(_deps(deps), run, import_id, ia=True)
    assert estimativa.by_step[Step.DOMAIN_PAID] == 2
    assert estimativa.estimated_cost_usd["search"] == Decimal("0.00")
    assert estimativa.estimated_cost_usd["llm"] == Decimal("0.00")


# --- R17: arredondamento ROUND_HALF_UP por parcela e total ---------------------------------


@pytest.mark.parametrize(("preco", "esperado"), [("0.0050", "0.01"), ("0.0049", "0.00")])
def test_parcela_bruta_arredonda_com_half_up_a_duas_casas(
    deps: Deps,
    make_company: MakeCompany,
    run: Run,
    db_session: AsyncSession,
    tmp_path: Path,
    preco: str,
    esperado: str,
) -> None:
    tarifas = _tarifas(tmp_path, {("brave", "search"): preco})
    empresa = _empresa(
        make_company, run, db_session, elegibilidade=E.ELIGIBLE, dominio=D.FREE_EXHAUSTED
    )
    estimativa = _estima(_deps(deps, tariffs=tarifas), run, empresa.import_id, busca=True)
    assert estimativa.estimated_cost_usd["search"] == Decimal(esperado)


def test_total_soma_as_parcelas_ja_arredondadas(
    deps: Deps, make_company: MakeCompany, run: Run, db_session: AsyncSession, tmp_path: Path
) -> None:
    # brutas: busca 0.0049 e IA 0.0049 somam 0.0098 (arredondaria para 0.01); cada uma vira 0.00
    tarifas = _tarifas(
        tmp_path,
        {("brave", "search"): "0.0049", ("openai", "match"): "0.0049"},
    )
    empresa = _empresa(
        make_company, run, db_session, elegibilidade=E.ELIGIBLE, dominio=D.FREE_EXHAUSTED
    )
    estimativa = _estima(_deps(deps, tariffs=tarifas), run, empresa.import_id, busca=True, ia=True)
    assert estimativa.estimated_cost_usd["search"] == Decimal("0.00")
    assert estimativa.estimated_cost_usd["llm"] == Decimal("0.00")
    assert estimativa.estimated_cost_usd["total"] == Decimal("0.00")


# --- R18: tarifa só para opção habilitada --------------------------------------------------


def test_opcao_desligada_nao_consulta_tarifa_de_busca(
    deps: Deps, make_company: MakeCompany, run: Run, db_session: AsyncSession, tmp_path: Path
) -> None:
    sem_brave = _tarifas(
        tmp_path,
        {("openai", "match"): "0.0010", ("millionverifier", "verify"): "0.0039"},
    )
    import_id = _lote_do_contexto(make_company, run, db_session)
    estimativa = _estima(_deps(deps, tariffs=sem_brave), run, import_id, ia=True)
    assert estimativa.estimated_cost_usd["search"] == Decimal("0.00")
    assert estimativa.by_step[Step.DOMAIN_PAID] == 2


def test_busca_ligada_sem_tarifa_vigente_falha_com_tariff_not_found(
    deps: Deps, make_company: MakeCompany, run: Run, db_session: AsyncSession, tmp_path: Path
) -> None:
    sem_brave = _tarifas(tmp_path, {("openai", "match"): "0.0010"})
    import_id = _lote_do_contexto(make_company, run, db_session)
    with pytest.raises(TariffNotFoundError):
        _estima(_deps(deps, tariffs=sem_brave), run, import_id, busca=True)


# --- R17: busca por empresa e teto ---------------------------------------------------------


def test_max_searches_por_empresa_dobra_o_custo_de_busca_e_muda_a_premissa(
    deps: Deps, make_company: MakeCompany, run: Run, db_session: AsyncSession
) -> None:
    import_id = _lote_do_contexto(make_company, run, db_session)
    estimativa = _estima(
        _deps(deps, settings=_settings(max_searches_per_company=2)),
        run,
        import_id,
        busca=True,
    )
    assert estimativa.estimated_cost_usd["search"] == Decimal("0.04")
    assert "2 busca por empresa" in estimativa.assumptions
    assert "1 busca por empresa" not in estimativa.assumptions


@pytest.mark.parametrize("elegibilidade", [E.PENDING, E.ELIGIBLE], ids=["PENDING", "ELIGIBLE"])
def test_empresas_sem_passada_gratuita_contam_como_busca_pelo_teto(
    elegibilidade: Eligibility,
    deps: Deps,
    make_company: MakeCompany,
    run: Run,
    db_session: AsyncSession,
) -> None:
    # ELIGIBLE sem passada gratuita: eligibility decidida, domain_state ainda PENDING
    primeira: CompanyRow | None = None
    for _ in range(8):
        row = _empresa(
            make_company, run, db_session, elegibilidade=elegibilidade, dominio=SEM_PASSADA
        )
        primeira = primeira or row
    assert primeira is not None
    estimativa = _estima(_deps(deps), run, primeira.import_id, busca=True)
    assert estimativa.by_step[Step.DOMAIN_PAID] == 8
    assert estimativa.by_step[Step.VALIDATE_PAID] == 0
    assert (
        "8 empresas ainda sem passada gratuita contadas como busca (teto)" in estimativa.assumptions
    )


def test_teto_sem_busca_ligada_nao_entra_na_conta_nem_na_premissa(
    deps: Deps, make_company: MakeCompany, run: Run, db_session: AsyncSession
) -> None:
    empresa = _empresa(make_company, run, db_session, elegibilidade=E.PENDING, dominio=SEM_PASSADA)
    estimativa = _estima(_deps(deps), run, empresa.import_id, ia=True)
    assert estimativa.by_step[Step.DOMAIN_PAID] == 0
    assert not any("(teto)" in premissa for premissa in estimativa.assumptions)


def test_max_companies_considera_as_primeiras_na_ordem_da_semeadura(
    deps: Deps,
    make_company: MakeCompany,
    run: Run,
    db_session: AsyncSession,
    cnpj_factory: CnpjFactory,
) -> None:
    # criadas na ordem inversa: se o corte seguisse a ordem de inserção, daria outra conta
    ordem = [
        ("60000006", "0001", E.ELIGIBLE, D.FREE_EXHAUSTED),
        ("50000005", "0001", E.ELIGIBLE, D.FREE_EXHAUSTED),
        ("40000004", "0001", E.ELIGIBLE, D.FREE_EXHAUSTED),
        ("30000003", "0001", E.ELIGIBLE, D.FREE_EXHAUSTED),
        ("20000002", "0001", E.ELIGIBLE, D.FREE_EXHAUSTED),
        ("10000001", "0002", E.ELIGIBLE, D.FREE_EXHAUSTED),
        ("10000001", "0001", E.ELIGIBLE, D.FREE_EXHAUSTED),
    ]
    import_id: UUID | None = None
    for raiz, ordem_filial, elegibilidade, dominio in ordem:
        row = _empresa(
            make_company,
            run,
            db_session,
            elegibilidade=elegibilidade,
            dominio=dominio,
            cnpj=cnpj_factory.numeric(root=raiz, order=ordem_filial),
        )
        import_id = import_id or row.import_id
    assert import_id is not None
    cinco = _estima(_deps(deps), run, import_id, max_companies=5, busca=True)
    assert cinco.companies == 5
    assert cinco.by_step[Step.DOMAIN_PAID] == 5
    tudo = _estima(_deps(deps), run, import_id, busca=True)
    assert tudo.companies == 7


# --- Universo vazio, contagens que não entram e formato ------------------------------------


def test_lote_vazio_da_tudo_zero(deps: Deps, run: Run) -> None:
    estimativa = _estima(_deps(deps), run, uuid4(), busca=True, ia=True, verificacao=True)
    assert estimativa.companies == 0
    assert estimativa.by_step == {Step.DOMAIN_PAID: 0, Step.VALIDATE_PAID: 0}
    assert all(valor == Decimal("0.00") for valor in estimativa.estimated_cost_usd.values())


def test_not_in_registry_e_ineligible_contam_so_em_companies(
    deps: Deps, make_company: MakeCompany, run: Run, db_session: AsyncSession
) -> None:
    fora = _empresa(
        make_company, run, db_session, elegibilidade=E.NOT_IN_REGISTRY, dominio=SEM_PASSADA
    )
    _empresa(make_company, run, db_session, elegibilidade=E.INELIGIBLE, dominio=SEM_PASSADA)
    estimativa = _estima(_deps(deps), run, fora.import_id, busca=True, ia=True)
    assert estimativa.companies == 2
    assert estimativa.by_step[Step.DOMAIN_PAID] == 0


def test_chaves_de_by_step_e_premissas_fixas(deps: Deps, run: Run) -> None:
    estimativa = _estima(_deps(deps), run, uuid4())
    assert set(estimativa.by_step) == {Step.DOMAIN_PAID, Step.VALIDATE_PAID}
    assert "1 busca por empresa" in estimativa.assumptions
    assert "tarifas de config/tariffs.toml" in estimativa.assumptions
    assert set(estimativa.estimated_cost_usd) == {"search", "llm", "email_verification", "total"}


def test_premissa_de_dominios_nao_confirmados_so_com_passo_pago_e_verificacao(
    deps: Deps, make_company: MakeCompany, run: Run, db_session: AsyncSession
) -> None:
    import_id = _lote_do_contexto(make_company, run, db_session)
    com = _estima(_deps(deps), run, import_id, ia=True, verificacao=True)
    sem_verificacao = _estima(_deps(deps), run, import_id, ia=True)
    sem_passo = _estima(_deps(deps), run, import_id, verificacao=True)
    premissa = "e-mails de domínios ainda não confirmados não entram na conta"
    assert premissa in com.assumptions
    assert premissa not in sem_verificacao.assumptions
    assert premissa not in sem_passo.assumptions


def test_estimativa_nao_grava_jobs_itens_nem_uso(
    deps: Deps, make_company: MakeCompany, run: Run, db_session: AsyncSession
) -> None:
    import_id = _lote_do_contexto(make_company, run, db_session)
    antes = _contagens_de_escrita(db_session, run)
    _estima(_deps(deps), run, import_id, busca=True, ia=True, verificacao=True)
    assert _contagens_de_escrita(db_session, run) == antes


def test_tarifas_do_padrao_do_projeto_cobrem_as_tres_operacoes(deps: Deps) -> None:
    # guarda: o lote do Contexto depende de brave/search, openai/match e millionverifier/verify
    for (provedor, operacao), preco in TARIFAS_PADRAO.items():
        assert deps.tariffs.unit_cost(provedor, operacao, TEST_NOW.date()) == Decimal(preco)


# --- R17: VALIDATE_PAID e a parcela de verificação (T7-27) ---------------------------------

FUTURO = TEST_NOW + timedelta(days=30)
PASSADO = TEST_NOW - timedelta(days=1)


def _elegivel(make_company: MakeCompany, run: Run, db_session: AsyncSession) -> CompanyRow:
    return _empresa(make_company, run, db_session, elegibilidade=E.ELIGIBLE, dominio=D.CONFIRMED)


def _email(
    run: Run,
    db_session: AsyncSession,
    valor: str,
    *,
    empresa: CompanyRow | None = None,
    dominio_id: UUID | None = None,
    status: EmailCheckStatus | None = EmailCheckStatus.NOT_CHECKED,
    stage: str | None = "free_passed",
    validade: Any = FUTURO,
    tipo: ContactType = ContactType.EMAIL,
) -> None:
    """Contato (da empresa ou do domínio) e, se `status`, a verificação do mesmo valor."""
    run(
        contacts_repo.upsert_contact(
            db_session,
            ContactUpsert(
                type=tipo,
                normalized_value=valor,
                origin=ContactOrigin.IMPORT if empresa else ContactOrigin.SITE,
                company_id=empresa.id if empresa else None,
                domain_id=dominio_id,
            ),
            pepper=TEST_PEPPER,
            now=TEST_NOW,
        )
    )
    if status is None:
        return
    metadados: dict[str, str | int | float | bool] = {} if stage is None else {"stage": stage}
    run(
        contacts_repo.upsert_contact_check(
            db_session,
            ContactCheckUpsert(
                type=tipo,
                normalized_value=valor,
                status=status,
                provider="local",
                expires_at=validade,
                metadata_minimized=metadados,
            ),
            pepper=TEST_PEPPER,
            now=TEST_NOW,
        )
    )


def _validar(deps: Deps, run: Run, import_id: UUID, **kw: Any) -> JobEstimate:
    return _estima(_deps(deps), run, import_id, verificacao=True, **kw)


def test_dez_emails_free_passed_valem_10_passos_e_4_centavos(
    deps: Deps, make_company: MakeCompany, run: Run, db_session: AsyncSession
) -> None:
    primeira = _elegivel(make_company, run, db_session)
    for n in range(10):
        dono = primeira if n == 0 else _elegivel(make_company, run, db_session)
        _email(run, db_session, f"contato{n}@empresa{n}.example", empresa=dono)
    estimativa = _validar(deps, run, primeira.import_id)
    assert estimativa.by_step[Step.VALIDATE_PAID] == 10
    assert estimativa.estimated_cost_usd["email_verification"] == Decimal("0.04")
    assert estimativa.estimated_cost_usd["total"] == Decimal("0.04")


@pytest.mark.parametrize(
    ("status", "stage", "validade", "conta"),
    [
        (EmailCheckStatus.NOT_CHECKED, "free_passed", FUTURO, True),
        (EmailCheckStatus.NOT_CHECKED, "free_passed", None, True),
        (EmailCheckStatus.NOT_CHECKED, "free_passed", PASSADO, False),
        (EmailCheckStatus.TEMPORARY_ERROR, "provider", None, True),
        (EmailCheckStatus.NOT_CHECKED, "provider", FUTURO, False),
        (EmailCheckStatus.NOT_CHECKED, None, FUTURO, False),
        (EmailCheckStatus.NOT_CHECKED, "outro", FUTURO, False),
        (EmailCheckStatus.TEMPORARY_ERROR, "free_passed", FUTURO, False),
        (EmailCheckStatus.DELIVERABLE, "free_passed", FUTURO, False),
        (None, None, None, False),
    ],
    ids=[
        "free_passed_valido",
        "free_passed_sem_validade",
        "free_passed_vencido",
        "erro_temporario_provider",
        "not_checked_outro_stage",
        "not_checked_sem_stage",
        "stage_desconhecido",
        "erro_temporario_stage_gratuito",
        "deliverable",
        "sem_verificacao",
    ],
)
def test_estado_da_verificacao_decide_se_o_email_conta(
    status: EmailCheckStatus | None,
    stage: str | None,
    validade: Any,
    conta: bool,
    deps: Deps,
    make_company: MakeCompany,
    run: Run,
    db_session: AsyncSession,
) -> None:
    empresa = _elegivel(make_company, run, db_session)
    _email(
        run, db_session, "a@empresa.example", empresa=empresa,
        status=status, stage=stage, validade=validade,
    )  # fmt: skip
    estimativa = _validar(deps, run, empresa.import_id)
    assert estimativa.by_step[Step.VALIDATE_PAID] == (1 if conta else 0)


def test_email_suprimido_nao_conta(
    deps: Deps, make_company: MakeCompany, run: Run, db_session: AsyncSession
) -> None:
    empresa = _elegivel(make_company, run, db_session)
    _email(run, db_session, "a@empresa.example", empresa=empresa)
    _email(run, db_session, "b@empresa.example", empresa=empresa)
    db_session.add(
        SuppressionRow(
            type=ContactType.EMAIL,
            value_hash=value_hash("b@empresa.example", TEST_PEPPER),
            reason=SuppressionReason.OPPOSITION,
            created_at=TEST_NOW,
        )
    )
    run(db_session.flush())
    assert _validar(deps, run, empresa.import_id).by_step[Step.VALIDATE_PAID] == 1


@pytest.mark.parametrize(("catch_all", "conta"), [(True, False), (False, True), (None, True)])
def test_dominio_catch_all_exclui_o_email_so_quando_verdadeiro(
    catch_all: bool | None,
    conta: bool,
    deps: Deps,
    make_company: MakeCompany,
    run: Run,
    db_session: AsyncSession,
) -> None:
    empresa = _elegivel(make_company, run, db_session)
    dominio = run(domains_repo.get_or_create_domain(db_session, "empresa.example"))
    run(domains_repo.set_catch_all(db_session, dominio.id, catch_all))
    _email(run, db_session, "a@empresa.example", empresa=empresa)
    estimativa = _validar(deps, run, empresa.import_id)
    assert estimativa.by_step[Step.VALIDATE_PAID] == (1 if conta else 0)


def test_mesmo_email_em_quatro_empresas_conta_uma_vez(
    deps: Deps, make_company: MakeCompany, run: Run, db_session: AsyncSession
) -> None:
    empresas = [_elegivel(make_company, run, db_session) for _ in range(4)]
    for empresa in empresas:
        _email(run, db_session, "comum@empresa.example", empresa=empresa)
    assert _validar(deps, run, empresas[0].import_id).by_step[Step.VALIDATE_PAID] == 1


def test_email_de_empresa_inelegivel_nao_conta(
    deps: Deps, make_company: MakeCompany, run: Run, db_session: AsyncSession
) -> None:
    fora = _empresa(make_company, run, db_session, elegibilidade=E.INELIGIBLE, dominio=SEM_PASSADA)
    _email(run, db_session, "a@empresa.example", empresa=fora)
    assert _validar(deps, run, fora.import_id).by_step[Step.VALIDATE_PAID] == 0


def test_email_de_empresa_fora_do_universo_nao_conta(
    deps: Deps,
    make_company: MakeCompany,
    run: Run,
    db_session: AsyncSession,
    cnpj_factory: CnpjFactory,
) -> None:
    dentro = _empresa(
        make_company, run, db_session, elegibilidade=E.ELIGIBLE, dominio=D.CONFIRMED,
        cnpj=cnpj_factory.numeric(root="10000001", order="0001"),
    )  # fmt: skip
    fora = _empresa(
        make_company, run, db_session, elegibilidade=E.ELIGIBLE, dominio=D.CONFIRMED,
        cnpj=cnpj_factory.numeric(root="20000002", order="0001"),
    )  # fmt: skip
    _email(run, db_session, "dentro@a.example", empresa=dentro)
    _email(run, db_session, "fora@b.example", empresa=fora)
    assert _validar(deps, run, dentro.import_id, max_companies=1).by_step[Step.VALIDATE_PAID] == 1
    assert _validar(deps, run, dentro.import_id).by_step[Step.VALIDATE_PAID] == 2


@pytest.mark.parametrize(
    ("status", "conta"),
    [(DomainLinkStatus.CONFIRMED, True), (DomainLinkStatus.CANDIDATE, False)],
)
def test_email_publicado_no_dominio_conta_so_com_vinculo_confirmado(
    status: DomainLinkStatus,
    conta: bool,
    deps: Deps,
    make_company: MakeCompany,
    run: Run,
    db_session: AsyncSession,
) -> None:
    empresa = _elegivel(make_company, run, db_session)
    dominio = run(domains_repo.get_or_create_domain(db_session, "site.example"))
    db_session.add(
        CompanyDomainRow(
            id=uuid4(),
            company_id=empresa.id,
            domain_id=dominio.id,
            kind=DomainLinkKind.WEBSITE,
            status=status,
            source=DomainSource.INFORMED,
            decided_by=None if status is DomainLinkStatus.CANDIDATE else DecidedBy.RULE,
            created_at=TEST_NOW,
            updated_at=TEST_NOW,
        )
    )
    run(db_session.flush())
    _email(run, db_session, "contato@site.example", dominio_id=dominio.id)
    estimativa = _validar(deps, run, empresa.import_id)
    assert estimativa.by_step[Step.VALIDATE_PAID] == (1 if conta else 0)


def test_telefone_nunca_conta(
    deps: Deps, make_company: MakeCompany, run: Run, db_session: AsyncSession
) -> None:
    empresa = _elegivel(make_company, run, db_session)
    _email(run, db_session, "11999990000", empresa=empresa, status=None, tipo=ContactType.PHONE)
    assert _validar(deps, run, empresa.import_id).by_step[Step.VALIDATE_PAID] == 0


def test_verificacao_desligada_da_zero_e_nao_consulta_tarifa_verify(
    deps: Deps, make_company: MakeCompany, run: Run, db_session: AsyncSession, tmp_path: Path
) -> None:
    sem_verify = _tarifas(tmp_path, {("brave", "search"): "0.0050"})
    empresa = _elegivel(make_company, run, db_session)
    _email(run, db_session, "a@empresa.example", empresa=empresa)
    estimativa = _estima(_deps(deps, tariffs=sem_verify), run, empresa.import_id, busca=True)
    assert estimativa.by_step[Step.VALIDATE_PAID] == 0
    assert estimativa.estimated_cost_usd["email_verification"] == Decimal("0.00")
