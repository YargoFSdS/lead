"""Cenários de `etapa_registry.feature` (spec 02 Parte II §7; R12, R13; plano T2-04).

Steps gravam `registry_records`, empresas e contatos direto pelos repositórios. Nenhum passo
chama a rede: a verificação de conexões e de provedores fakes fica nos `Então`.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from typing import Any

from pytest_bdd import given, parsers, scenarios, then, when
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import PermanentError
from app.core.normalize import cnpj_is_head
from app.domain.enums import ContactOrigin, Eligibility, EmailDomainKind, RegistryStatus, Step
from app.repositories import companies as companies_repo
from app.repositories import registry as registry_repo
from app.repositories.models import ContactRow, EvidenceRow, RegistryRecordRow
from app.repositories.types import CompanyUpsert, RegistryRecordUpsert
from tests.acceptance.conftest import ScenarioState, ensure_import, save_company_contact
from tests.acceptance.t2.conftest import T2State, empresa_da_etapa, hora, roda_registry
from tests.conftest import Fakes
from tests.fixtures.cnpj import CnpjFactory

scenarios("t2/etapa_registry.feature")

_CNPJ = r'"(?P<cnpj>[^"]*)"'
_HORARIO = r"(?P<horario>\d{2}:\d{2})"


def _grava_registro(
    t2: T2State,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
    cnpj: str,
    *,
    status: RegistryStatus,
    is_head: bool,
    dominio: str | None = None,
    tipo: EmailDomainKind | None = None,
) -> None:
    """Grava (ou regrava) o registro do cadastro do CNPJ, no snapshot da carga do cenário."""
    atual = run(registry_repo.get_registry_record(db_session, cnpj))
    if dominio is None and atual is not None:
        dominio, tipo = atual.email_domain, atual.email_domain_kind
    registro = RegistryRecordUpsert(
        cnpj=cnpj,
        status=status,
        status_date=None,
        is_head=is_head,
        legal_nature_code=None,
        cnae_main=None,
        email_domain=dominio,
        email_domain_kind=tipo,
        snapshot=ctx.extra["snapshot"],
    )
    run(registry_repo.bulk_upsert_registry_records(db_session, [registro], now=t2.load_time))


def _importa_empresa(
    t2: T2State,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
    cnpj: str,
    horario: str,
) -> None:
    """Cria a empresa com `companies.created_at` = `horario` e a registra pelo CNPJ."""
    momento = hora(horario)
    import_id = ensure_import(ctx, db_session, run, momento)
    company_id, _ = run(
        companies_repo.upsert_company(
            db_session, CompanyUpsert(cnpj=cnpj, import_id=import_id), now=momento
        )
    )
    company = run(companies_repo.get_company(db_session, company_id))
    assert company is not None
    assert company.created_at == momento
    ctx.companies[cnpj] = company_id
    ctx.cnpjs[cnpj] = cnpj
    t2.current_cnpj = cnpj


@given(parsers.re(r'a carga do snapshot "(?P<snapshot>[^"]*)" foi executada às ' + _HORARIO + "$"))
def _given_carga(
    snapshot: str,
    horario: str,
    t2: T2State,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
    cnpj_factory: CnpjFactory,
) -> None:
    t2.load_time = hora(horario)
    ctx.extra["snapshot"] = snapshot
    # registro-sentinela: existe "última carga", sem pertencer a nenhuma empresa do cenário
    sentinela = RegistryRecordUpsert(
        cnpj=cnpj_factory.numeric(),
        status=RegistryStatus.ACTIVE,
        status_date=None,
        is_head=True,
        legal_nature_code=None,
        cnae_main=None,
        email_domain=None,
        email_domain_kind=None,
        snapshot=snapshot,
    )
    run(registry_repo.bulk_upsert_registry_records(db_session, [sentinela], now=t2.load_time))


@given(parsers.parse("nenhum registro do cadastro existe"))
def _given_sem_registros(db_session: AsyncSession, run: Callable[..., Any]) -> None:
    run(db_session.execute(delete(RegistryRecordRow)))


@given(
    parsers.re(r"a empresa " + _CNPJ + r" importada às " + _HORARIO + r" sem registro do cadastro$")
)
def _given_sem_registro(
    cnpj: str,
    horario: str,
    t2: T2State,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    _importa_empresa(t2, ctx, db_session, run, cnpj, horario)


@given(
    parsers.re(
        r"a empresa " + _CNPJ + r" importada às " + _HORARIO + r" com registro do cadastro"
        r' em situação (?P<status>[A-Z_]+) e domínio de e-mail "(?P<dominio>[^"]*)" do tipo'
        r" (?P<tipo>[A-Z_]+)$"
    )
)
def _given_com_registro_e_dominio(
    cnpj: str,
    horario: str,
    status: str,
    dominio: str,
    tipo: str,
    t2: T2State,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    _importa_empresa(t2, ctx, db_session, run, cnpj, horario)
    _grava_registro(
        t2,
        ctx,
        db_session,
        run,
        cnpj,
        status=RegistryStatus[status],
        is_head=cnpj_is_head(cnpj),
        dominio=dominio,
        tipo=EmailDomainKind[tipo],
    )


@given(
    parsers.re(
        r"a empresa " + _CNPJ + r" importada às " + _HORARIO + r" com registro do cadastro"
        r" em situação (?P<status>[A-Z_]+)$"
    )
)
def _given_com_registro(
    cnpj: str,
    horario: str,
    status: str,
    t2: T2State,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    _importa_empresa(t2, ctx, db_session, run, cnpj, horario)
    _grava_registro(
        t2, ctx, db_session, run, cnpj, status=RegistryStatus[status], is_head=cnpj_is_head(cnpj)
    )


@given(
    parsers.re(
        r'a empresa "(?P<cnpj>[^"]*)" importada às (?P<horario>\d{2}:\d{2}) com elegibilidade'
        r" (?P<eleg>[A-Z_]+)$"
    )
)
def _given_com_elegibilidade(
    cnpj: str,
    horario: str,
    eleg: str,
    t2: T2State,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    _importa_empresa(t2, ctx, db_session, run, cnpj, horario)
    run(
        companies_repo.set_eligibility(
            db_session, ctx.companies[cnpj], Eligibility[eleg], now=hora(horario)
        )
    )


@given(
    parsers.re(
        r"a empresa " + _CNPJ + r" importada às " + _HORARIO + r" e marcada como não matriz$"
    )
)
def _given_nao_matriz(
    cnpj: str,
    horario: str,
    t2: T2State,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    _importa_empresa(t2, ctx, db_session, run, cnpj, horario)
    company = run(companies_repo.get_company(db_session, ctx.companies[cnpj]))
    assert company is not None
    assert company.is_head is False


@given(
    parsers.re(
        r"o registro do cadastro da empresa está em situação (?P<status>[A-Z_]+)"
        r"(?P<matriz> e indica matriz)?$"
    )
)
def _given_registro_da_empresa(
    status: str,
    matriz: str | None,
    t2: T2State,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    assert t2.current_cnpj is not None
    cnpj = t2.current_cnpj
    _grava_registro(
        t2,
        ctx,
        db_session,
        run,
        cnpj,
        status=RegistryStatus[status],
        is_head=True if matriz else cnpj_is_head(cnpj),
    )


@given(parsers.parse("a etapa REGISTRY já rodou para a empresa"))
def _given_etapa_ja_rodou(
    t2: T2State,
    ctx: ScenarioState,
    handlers: dict[Step, Any],
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: Any,
) -> None:
    assert t2.current_cnpj is not None
    roda_registry(t2, ctx, t2.current_cnpj, handlers, db_session, run, clock)
    assert ctx.error is None
    assert ctx.result is not None


@given(
    parsers.re(
        r'a empresa "(?P<cnpj>[^"]*)" tem os contatos do cadastro "(?P<valor_1>[^"]*)", '
        r'"(?P<valor_2>[^"]*)" e "(?P<valor_3>[^"]*)"$'
    )
)
def _given_contatos_do_cadastro(
    cnpj: str,
    valor_1: str,
    valor_2: str,
    valor_3: str,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    for valor in (valor_1, valor_2, valor_3):
        save_company_contact(ctx, valor, cnpj, ContactOrigin.REGISTRY, db_session, run)


@given(parsers.re(r'a empresa "(?P<cnpj>[^"]*)" já tem o contato importado "(?P<valor>[^"]*)"$'))
def _given_contato_importado(
    cnpj: str,
    valor: str,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    save_company_contact(ctx, valor, cnpj, ContactOrigin.IMPORT, db_session, run)


@when(parsers.parse("a etapa REGISTRY roda para a empresa"))
def _when_etapa_registry(
    t2: T2State,
    ctx: ScenarioState,
    handlers: dict[Step, Any],
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: Any,
) -> None:
    assert t2.current_cnpj is not None
    roda_registry(t2, ctx, t2.current_cnpj, handlers, db_session, run, clock)


@then(parsers.re(r"a elegibilidade da empresa continua (?P<eleg>[A-Z_]+)$"))
def _then_elegibilidade_continua(
    eleg: str,
    t2: T2State,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    db_session.expire_all()
    company = run(
        companies_repo.get_company(db_session, empresa_da_etapa(t2, ctx, db_session, run))
    )
    assert company is not None
    assert company.eligibility == Eligibility[eleg]


@then(parsers.re(r'a etapa devolve o contador "(?P<chave>[^"]*)" igual a (?P<n>\d+)$'))
def _then_contador_igual(chave: str, n: str, ctx: ScenarioState) -> None:
    assert ctx.result is not None
    assert ctx.result.counters.get(chave) == int(n)


@then(parsers.re(r'a etapa não devolve o contador "(?P<chave>[^"]*)"$'))
def _then_contador_ausente(chave: str, ctx: ScenarioState) -> None:
    assert ctx.result is not None
    assert chave not in ctx.result.counters


@then(parsers.parse("o erro da etapa é definitivo"))
def _then_erro_definitivo(ctx: ScenarioState) -> None:
    assert isinstance(ctx.error, PermanentError)
    assert ctx.error.retryable is False


@then(parsers.parse("nenhum provedor fake recebeu chamada"))
def _then_nenhum_fake(fakes: Fakes) -> None:
    for campo in dataclasses.fields(fakes):
        fake = getattr(fakes, campo.name)
        assert not getattr(fake, "calls", []), campo.name
    assert not fakes.budget.charges


@then(parsers.parse("nenhuma conexão de rede foi tentada"))
def _then_sem_rede(t2: T2State) -> None:
    assert t2.network_attempts == 0


@then(parsers.re(r'a empresa "(?P<cnpj>[^"]*)" continua marcada como não matriz$'))
def _then_continua_nao_matriz(
    cnpj: str, ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    db_session.expire_all()
    company = run(companies_repo.get_company(db_session, ctx.companies[cnpj]))
    assert company is not None
    assert company.is_head is False


@then(parsers.parse("o registro do cadastro da empresa continua indicando matriz"))
def _then_registro_continua_matriz(
    t2: T2State, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    assert t2.current_cnpj is not None
    db_session.expire_all()
    registro = run(registry_repo.get_registry_record(db_session, t2.current_cnpj))
    assert registro is not None
    assert registro.is_head is True


@then(parsers.parse("nenhuma evidência foi criada"))
def _then_nenhuma_evidencia(db_session: AsyncSession, run: Callable[..., Any]) -> None:
    total = run(db_session.scalar(select(func.count()).select_from(EvidenceRow)))
    assert total == 0


@then(parsers.re(r'a empresa "(?P<cnpj>[^"]*)" tem exatamente (?P<n>\d+) contatos$'))
def _then_exatamente_contatos(
    cnpj: str, n: str, ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    total = run(
        db_session.scalar(
            select(func.count())
            .select_from(ContactRow)
            .where(ContactRow.company_id == ctx.companies[cnpj])
        )
    )
    assert total == int(n)
