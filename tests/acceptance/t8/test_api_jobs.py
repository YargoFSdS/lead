"""Cenários Jobs pela API (spec 08, §7.3): criação, idempotência, estimativa, progresso e
cancelamento.

Steps que só este `.feature` usa ficam aqui, com prefixo `job_` para não sobrescrever steps do
conftest. Os compartilhados (resposta, status, corpo, cabeçalho, provedor) vêm do conftest.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Callable
from decimal import Decimal
from typing import Any
from uuid import UUID

import httpx
from pytest_bdd import given, parsers, scenarios, then, when
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.core.settings import Settings
from app.domain.deps import Deps
from app.domain.enums import ImportKind, JobItemStatus, JobStatus, Step
from app.repositories.models import JobItemRow, JobRow, ProviderUsageRow
from tests.acceptance.t8 import _http
from tests.acceptance.t8 import factories as fab
from tests.acceptance.t8._banco import contar, em_tx
from tests.acceptance.t8.conftest import T8State, _app, _envia
from tests.acceptance.t8.fakes import FakeEstimator
from tests.fixtures.cnpj import CnpjFactory

scenarios("t8/api_jobs.feature")

_CABECALHO_IDEMPOTENCIA = "Idempotency-Key"
_ROTA_JOBS = "/api/v1/jobs"
_ETAPAS = {etapa.value for etapa in Step}
_STATUS_ITENS = {status.value for status in JobItemStatus}
_CUSTOS_ESTIMATIVA = {"search", "llm", "email_verification", "total"}
_OPCOES_PAGAS = ("search_enabled", "llm_enabled", "email_verification_enabled")


# ---------- auxiliares ----------


def _ref(t8: T8State, ref: str) -> UUID:
    """Nome do cenário ("lote-A", "job-1") ou UUID literal."""
    if ref in t8.names:
        valor: UUID = t8.names[ref]
        return valor
    return UUID(ref)


def _corpo_base(t8: T8State, ref: str) -> dict[str, Any]:
    return {"import_id": str(_ref(t8, ref))}


def _define(corpo: dict[str, Any], caminho: str, valor: Any) -> None:
    """Põe `valor` em `caminho` (com ponto, ex.: `options.search_enabled`) do corpo."""
    *pais, folha = caminho.split(".")
    alvo = corpo
    for chave in pais:
        alvo = alvo.setdefault(chave, {})
    alvo[folha] = valor


def _cria(
    t8: T8State,
    deps: Deps,
    settings: Settings,
    run: Callable[..., Any],
    *,
    chave: str,
    corpo: dict[str, Any],
) -> None:
    """POST /jobs com a chave de idempotência (marcador) e acumula a resposta em `responses`."""
    cabecalhos: dict[str, Any] = {}
    valor_chave = _http.marcador(chave)
    if valor_chave is not None:
        # bytes UTF-8: o httpx recusa texto não ASCII em cabeçalho (cenário "chave com espaço")
        cabecalhos[_CABECALHO_IDEMPOTENCIA] = valor_chave.encode()
    t8.names["job:chave"] = chave
    t8.names["job:corpo"] = corpo
    _envia(
        t8,
        deps,
        settings,
        run,
        "POST",
        _ROTA_JOBS,
        key=t8.api_key,
        json=corpo,
        headers=cabecalhos,
    )
    if t8.response is not None:
        t8.responses.append(t8.response)


def _resposta_json(t8: T8State) -> Any:
    assert t8.response is not None, "a aplicação não devolveu resposta"
    return t8.response.json()


def _enfileira(
    t8: T8State,
    clock: FrozenClock,
    run: Callable[..., Any],
    job_id: UUID,
    empresas: list[UUID],
    etapa: str,
    status: str,
    quantidade: int,
) -> None:
    """Põe `quantidade` empresas do lote, ainda sem item nesta etapa, no status pedido."""
    chave_usadas = f"{job_id}:{etapa}"
    usadas: set[UUID] = t8.names.setdefault(chave_usadas, set())
    livres = [empresa for empresa in empresas if empresa not in usadas][:quantidade]
    assert len(livres) == quantidade, "o lote não tem empresas livres para esta etapa"
    usadas.update(livres)
    fab.job_items(
        run,
        t8.session_factory,
        now=clock.now(),
        job_id=job_id,
        company_ids=livres,
        step=Step(etapa),
        status=JobItemStatus(status),
    )


def _le_job(t8: T8State, run: Callable[..., Any], job_id: UUID, coluna: Any) -> Any:
    """Lê uma coluna do job no banco numa transação própria."""

    async def _le(sessao: AsyncSession) -> Any:
        consulta = select(coluna).where(JobRow.id == job_id)
        return (await sessao.execute(consulta)).scalar_one()

    return em_tx(run, t8.session_factory, _le)


def _cria_job_no_banco(
    t8: T8State,
    clock: FrozenClock,
    run: Callable[..., Any],
    *,
    nome: str,
    estado: str,
    lote: str,
    orcamento: str,
    reservado: str,
    gasto: str,
) -> None:
    job_id = fab.new_job(
        run,
        t8.session_factory,
        now=clock.now(),
        import_id=_ref(t8, lote),
        status=JobStatus(estado),
        budget=orcamento,
        reserved=reservado,
        spent=gasto,
    )
    t8.names[nome] = job_id
    t8.names[f"{nome}:lote"] = lote


# ---------- contexto ----------


@given(
    parsers.re(r'^uma importação de empresas concluída "(?P<nome>[^"]*)" com (?P<n>\d+) empresas$')
)
def job_importacao_de_empresas(
    t8: T8State,
    clock: FrozenClock,
    run: Callable[..., Any],
    cnpj_factory: CnpjFactory,
    nome: str,
    n: str,
) -> None:
    import_id = fab.new_import(run, t8.session_factory, now=clock.now())
    ids: list[UUID] = []
    for indice in range(1, int(n) + 1):
        empresa = fab.new_company(
            run,
            t8.session_factory,
            now=clock.now(),
            name=f"Empresa {nome} {indice}",
            cnpj=cnpj_factory.numeric(),
            import_id=import_id,
        )
        ids.append(empresa.id)
    t8.names[nome] = import_id
    t8.names[f"{nome}:empresas"] = ids


@given(parsers.re(r'^uma importação de decisões de revisão concluída "(?P<nome>[^"]*)"$'))
def job_importacao_de_decisoes(
    t8: T8State, clock: FrozenClock, run: Callable[..., Any], nome: str
) -> None:
    t8.names[nome] = fab.new_import(
        run, t8.session_factory, now=clock.now(), kind=ImportKind.REVIEW_DECISIONS
    )


@given(parsers.re(r'^JOB_DEFAULT_BUDGET_USD configurado em "(?P<valor>[^"]*)"$'))
def job_orcamento_padrao(t8: T8State, valor: str) -> None:
    t8.default_budget = valor
    t8.app = None


@given(parsers.re(r'^um job "(?P<nome>[^"]*)" em "(?P<estado>[^"]*)" para "(?P<lote>[^"]*)"$'))
def job_um_job_em_estado(
    t8: T8State, clock: FrozenClock, run: Callable[..., Any], nome: str, estado: str, lote: str
) -> None:
    _cria_job_no_banco(
        t8,
        clock,
        run,
        nome=nome,
        estado=estado,
        lote=lote,
        orcamento="10.00",
        reservado="0",
        gasto="0",
    )


@given(
    parsers.re(
        r'^um job "(?P<nome>[^"]*)" em "(?P<estado>[^"]*)" para "(?P<lote>[^"]*)" '
        r'com orçamento "(?P<orcamento>[^"]*)", reservado "(?P<reservado>[^"]*)" '
        r'e gasto "(?P<gasto>[^"]*)"$'
    )
)
def job_um_job_com_valores(
    t8: T8State,
    clock: FrozenClock,
    run: Callable[..., Any],
    nome: str,
    estado: str,
    lote: str,
    orcamento: str,
    reservado: str,
    gasto: str,
) -> None:
    _cria_job_no_banco(
        t8,
        clock,
        run,
        nome=nome,
        estado=estado,
        lote=lote,
        orcamento=orcamento,
        reservado=reservado,
        gasto=gasto,
    )


@given(parsers.re(r'^o job "(?P<nome>[^"]*)" tem os itens$'))
def job_tem_itens(
    t8: T8State,
    clock: FrozenClock,
    run: Callable[..., Any],
    nome: str,
    datatable: list[list[str]],
) -> None:
    job_id = _ref(t8, nome)
    lote = t8.names[f"{nome}:lote"]
    empresas: list[UUID] = t8.names[f"{lote}:empresas"]
    for etapa, status, quantidade in datatable[1:]:  # a primeira linha é o cabeçalho
        _enfileira(t8, clock, run, job_id, empresas, etapa, status, int(quantidade))


@given(
    parsers.re(
        r'^o job "(?P<nome>[^"]*)" tem uso do provedor "(?P<provedor>[^"]*)" '
        r'na operação "(?P<operacao>[^"]*)" com (?P<unidades>\d+) unidades, '
        r'estimado "(?P<estimado>[^"]*)" e real "(?P<real>[^"]*)"$'
    )
)
def job_tem_uso_do_provedor(
    t8: T8State,
    clock: FrozenClock,
    run: Callable[..., Any],
    nome: str,
    provedor: str,
    operacao: str,
    unidades: str,
    estimado: str,
    real: str,
) -> None:
    fab.usage(
        run,
        t8.session_factory,
        now=clock.now(),
        job_id=_ref(t8, nome),
        provider=provedor,
        operation=operacao,
        units=int(unidades),
        estimated=estimado,
        actual=real,
    )


@given(
    parsers.re(
        r"^o estimador fake devolve (?P<empresas>\d+) empresas, "
        r'(?P<n1>\d+) em "(?P<e1>[^"]*)" e (?P<n2>\d+) em "(?P<e2>[^"]*)", '
        r'com total "(?P<total>[^"]*)"$'
    )
)
def job_estimador_devolve(
    t8: T8State,
    empresas: str,
    n1: str,
    e1: str,
    n2: str,
    e2: str,
    total: str,
) -> None:
    t8.estimator = FakeEstimator(
        companies=int(empresas),
        by_step={Step(e1): int(n1), Step(e2): int(n2)},
        estimated_cost_usd={
            "search": Decimal("0.01"),
            "llm": Decimal("0.01"),
            "email_verification": Decimal("0.03"),
            "total": Decimal(total),
        },
    )
    t8.app = None


@given(
    parsers.re(
        r'^o cliente autenticado criou um job para "(?P<ref>[^"]*)" '
        r'com a chave de idempotência "(?P<chave>[^"]*)"$'
    )
)
def job_criou_sem_corpo(
    t8: T8State,
    deps: Deps,
    settings: Settings,
    run: Callable[..., Any],
    ref: str,
    chave: str,
) -> None:
    _cria(t8, deps, settings, run, chave=chave, corpo=_corpo_base(t8, ref))


@given(
    parsers.re(
        r'^o cliente autenticado criou um job para "(?P<ref>[^"]*)" '
        r'com a chave de idempotência "(?P<chave>[^"]*)" e orçamento "(?P<orcamento>[^"]*)"$'
    )
)
def job_criou_com_orcamento(
    t8: T8State,
    deps: Deps,
    settings: Settings,
    run: Callable[..., Any],
    ref: str,
    chave: str,
    orcamento: str,
) -> None:
    corpo = _corpo_base(t8, ref)
    corpo["budget_usd"] = orcamento
    _cria(t8, deps, settings, run, chave=chave, corpo=corpo)


# ---------- ações ----------


@when(
    parsers.re(
        r'^o cliente autenticado cria um job para (?:a importação )?"(?P<ref>[^"]*)" '
        r'com a chave de idempotência "(?P<chave>[^"]*)"$'
    )
)
def job_cria_sem_corpo(
    t8: T8State,
    deps: Deps,
    settings: Settings,
    run: Callable[..., Any],
    ref: str,
    chave: str,
) -> None:
    _cria(t8, deps, settings, run, chave=chave, corpo=_corpo_base(t8, ref))


@when(
    parsers.re(
        r'^o cliente autenticado cria um job para (?:a importação )?"(?P<ref>[^"]*)" '
        r'com a chave de idempotência "(?P<chave>[^"]*)" e o corpo$'
    )
)
def job_cria_com_corpo(
    t8: T8State,
    deps: Deps,
    settings: Settings,
    run: Callable[..., Any],
    ref: str,
    chave: str,
    docstring: str,
) -> None:
    corpo = _corpo_base(t8, ref)
    corpo.update(json.loads(docstring))  # a docstring é mesclada por cima da base
    _cria(t8, deps, settings, run, chave=chave, corpo=corpo)


@when(
    parsers.re(
        r'^o cliente autenticado cria um job para (?:a importação )?"(?P<ref>[^"]*)" '
        r'com a chave de idempotência "(?P<chave>[^"]*)" e orçamento "(?P<orcamento>[^"]*)"$'
    )
)
def job_cria_com_orcamento(
    t8: T8State,
    deps: Deps,
    settings: Settings,
    run: Callable[..., Any],
    ref: str,
    chave: str,
    orcamento: str,
) -> None:
    corpo = _corpo_base(t8, ref)
    corpo["budget_usd"] = orcamento
    _cria(t8, deps, settings, run, chave=chave, corpo=corpo)


@when(
    parsers.re(
        r'^o cliente autenticado cria um job para (?:a importação )?"(?P<ref>[^"]*)" '
        r'com a chave de idempotência "(?P<chave>[^"]*)" e o campo (?P<campo>\S+) '
        r"igual a (?P<valor>.+)$"
    )
)
def job_cria_com_campo(
    t8: T8State,
    deps: Deps,
    settings: Settings,
    run: Callable[..., Any],
    ref: str,
    chave: str,
    campo: str,
    valor: str,
) -> None:
    corpo = _corpo_base(t8, ref)
    _define(corpo, campo, json.loads(valor))
    _cria(t8, deps, settings, run, chave=chave, corpo=corpo)


@when(
    parsers.re(
        r"^o cliente autenticado repete a mesma requisição "
        r'com a chave de idempotência "(?P<chave>[^"]*)"$'
    )
)
def job_repete_requisicao(
    t8: T8State, deps: Deps, settings: Settings, run: Callable[..., Any], chave: str
) -> None:
    assert chave == t8.names["job:chave"], "a repetição precisa da chave da primeira requisição"
    _cria(t8, deps, settings, run, chave=chave, corpo=t8.names["job:corpo"])


@when(
    parsers.re(
        r'^(?P<n>\d+) requisições simultâneas criam um job para "(?P<ref>[^"]*)" '
        r'com a chave de idempotência "(?P<chave>[^"]*)"$'
    )
)
def job_requisicoes_simultaneas(
    t8: T8State,
    deps: Deps,
    settings: Settings,
    run: Callable[..., Any],
    n: str,
    ref: str,
    chave: str,
) -> None:
    app = _app(t8, deps, settings)
    corpo = _corpo_base(t8, ref)
    cabecalhos: dict[str, str] = {_http.CABECALHO_CHAVE: t8.api_key}
    valor_chave = _http.marcador(chave)
    if valor_chave is not None:
        cabecalhos[_CABECALHO_IDEMPOTENCIA] = valor_chave

    async def _todas() -> list[httpx.Response]:
        transporte = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transporte, base_url=_http.BASE_URL) as cliente:
            return list(
                await asyncio.gather(
                    *(
                        cliente.post(_ROTA_JOBS, json=corpo, headers=cabecalhos)
                        for _ in range(int(n))
                    )
                )
            )

    respostas: list[httpx.Response] = run(_todas())
    t8.responses = respostas
    t8.response = respostas[-1]


@when(
    parsers.re(
        r'^o cliente autenticado pede estimativa para "(?P<ref>[^"]*)" '
        r"sem chave de idempotência com as três opções pagas ligadas$"
    )
)
def job_pede_estimativa(
    t8: T8State, deps: Deps, settings: Settings, run: Callable[..., Any], ref: str
) -> None:
    corpo = _corpo_base(t8, ref)
    corpo["estimate_only"] = True
    corpo["options"] = dict.fromkeys(_OPCOES_PAGAS, True)
    _envia(t8, deps, settings, run, "POST", _ROTA_JOBS, key=t8.api_key, json=corpo)


@when(parsers.re(r'^o cliente autenticado consulta o job "(?P<ref>[^"]*)"$'))
def job_consulta(
    t8: T8State, deps: Deps, settings: Settings, run: Callable[..., Any], ref: str
) -> None:
    _envia(t8, deps, settings, run, "GET", f"{_ROTA_JOBS}/{_ref(t8, ref)}", key=t8.api_key)


@when(parsers.re(r'^o cliente autenticado cancela o job "(?P<ref>[^"]*)"$'))
def job_cancela(
    t8: T8State, deps: Deps, settings: Settings, run: Callable[..., Any], ref: str
) -> None:
    _envia(
        t8,
        deps,
        settings,
        run,
        "POST",
        f"{_ROTA_JOBS}/{_ref(t8, ref)}/cancel",
        key=t8.api_key,
    )


# ---------- criação ----------


@then(parsers.re(r'^o cabeçalho "Location" aponta para "(?P<caminho>[^"]*)"$'))
def job_location(t8: T8State, caminho: str) -> None:
    assert t8.response is not None
    esperado = caminho.replace("<job_id>", str(_resposta_json(t8)["job_id"]))
    assert t8.response.headers.get("Location") == esperado


@then(parsers.re(r"^existe (?P<n>\d+) jobs? no banco$"))
def job_existe_n(t8: T8State, run: Callable[..., Any], n: str) -> None:
    assert contar(run, t8.session_factory, JobRow) == int(n)


@then(parsers.re(r'^existe (?P<n>\d+) jobs? no banco com orçamento "(?P<orcamento>[^"]*)"$'))
def job_existe_n_com_orcamento(
    t8: T8State, run: Callable[..., Any], n: str, orcamento: str
) -> None:
    onde = JobRow.budget_usd == Decimal(orcamento)
    assert contar(run, t8.session_factory, JobRow, onde) == int(n)


@then(
    parsers.re(
        r'^existe (?P<n>\d+) jobs? no banco com status "(?P<status>[^"]*)" '
        r'e orçamento "(?P<orcamento>[^"]*)"$'
    )
)
def job_existe_n_com_status_e_orcamento(
    t8: T8State, run: Callable[..., Any], n: str, status: str, orcamento: str
) -> None:
    onde = (JobRow.status == JobStatus(status), JobRow.budget_usd == Decimal(orcamento))
    assert contar(run, t8.session_factory, JobRow, *onde) == int(n)


@then(parsers.re(r"^não existe job no banco$"))
def job_nao_existe_job(t8: T8State, run: Callable[..., Any]) -> None:
    assert contar(run, t8.session_factory, JobRow) == 0


@then(parsers.re(r"^não existe item de job no banco$"))
def job_nao_existe_item(t8: T8State, run: Callable[..., Any]) -> None:
    assert contar(run, t8.session_factory, JobItemRow) == 0


@then(parsers.re(r"^nenhum item de job foi processado durante a requisição$"))
def job_nenhum_item_processado(t8: T8State, run: Callable[..., Any]) -> None:
    # A T8 só grava o job em QUEUED; quem semeia e processa itens é a T7, fora da requisição.
    assert contar(run, t8.session_factory, JobItemRow) == 0


@then(parsers.re(r"^nenhum uso de provedor foi registrado$"))
def job_nenhum_uso_de_provedor(t8: T8State, run: Callable[..., Any]) -> None:
    assert contar(run, t8.session_factory, ProviderUsageRow) == 0


@then(parsers.re(r'^o job criado tem orçamento "(?P<valor>[^"]*)"$'))
def job_criado_tem_orcamento(t8: T8State, valor: str) -> None:
    assert _resposta_json(t8)["budget_usd"] == valor


@then(parsers.re(r"^o job criado tem as três opções pagas desligadas$"))
def job_criado_opcoes_desligadas(t8: T8State) -> None:
    opcoes = _resposta_json(t8)["options"]
    assert all(opcoes[nome] is False for nome in _OPCOES_PAGAS)


@then(parsers.re(r"^o job criado não tem limite de empresas$"))
def job_criado_sem_limite(t8: T8State) -> None:
    assert _resposta_json(t8)["max_companies"] is None


@then(parsers.re(r'^o "(?P<campo>[^"]*)" é o mesmo da primeira resposta$'))
def job_mesmo_campo_da_primeira(t8: T8State, campo: str) -> None:
    assert len(t8.responses) >= 2, "é preciso ter a primeira resposta e a repetição"
    assert t8.responses[0].json()[campo] == _resposta_json(t8)[campo]


@then(parsers.re(r"^todas as respostas têm status (?P<status>\d+)$"))
def job_todas_com_status(t8: T8State, status: str) -> None:
    assert t8.responses, "não há respostas guardadas"
    assert all(r.status_code == int(status) for r in t8.responses)


@then(parsers.re(r'^todas as respostas têm o mesmo "(?P<campo>[^"]*)"$'))
def job_todas_mesmo_campo(t8: T8State, campo: str) -> None:
    valores = {r.json()[campo] for r in t8.responses}
    assert len(valores) == 1


# ---------- estimativa ----------


@then(parsers.re(r'^o corpo tem "(?P<campo>[^"]*)" (?P<n>\d+)$'))
def job_corpo_tem_numero(t8: T8State, campo: str, n: str) -> None:
    assert _resposta_json(t8)[campo] == int(n)


@then(
    parsers.re(
        r'^o corpo tem "by_step" com "(?P<e1>[^"]*)" (?P<n1>\d+) e "(?P<e2>[^"]*)" (?P<n2>\d+)$'
    )
)
def job_corpo_by_step(t8: T8State, e1: str, n1: str, e2: str, n2: str) -> None:
    assert _resposta_json(t8)["by_step"] == {e1: int(n1), e2: int(n2)}


@then(parsers.re(r'^o corpo tem "estimated_cost_usd" com as chaves (?P<chaves>.+)$'))
def job_corpo_chaves_de_custo(t8: T8State, chaves: str) -> None:
    esperadas = set(re.findall(r'"([^"]*)"', chaves))
    assert esperadas == _CUSTOS_ESTIMATIVA
    assert set(_resposta_json(t8)["estimated_cost_usd"]) == esperadas


@then(parsers.re(r"^todos os valores de custo são textos com duas casas decimais$"))
def job_custos_duas_casas(t8: T8State) -> None:
    for nome, valor in _resposta_json(t8)["estimated_cost_usd"].items():
        assert isinstance(valor, str), f"custo {nome} não é texto"
        assert re.fullmatch(r"\d+\.\d{2}", valor), f"custo {nome} sem duas casas"


# ---------- progresso ----------


@then(
    parsers.re(
        r'^o corpo tem "budget_usd" "(?P<orcamento>[^"]*)", '
        r'"reserved_usd" "(?P<reservado>[^"]*)" e "spent_usd" "(?P<gasto>[^"]*)"$'
    )
)
def job_corpo_valores_de_custo(t8: T8State, orcamento: str, reservado: str, gasto: str) -> None:
    corpo = _resposta_json(t8)
    assert corpo["budget_usd"] == orcamento
    assert corpo["reserved_usd"] == reservado
    assert corpo["spent_usd"] == gasto


@then(
    parsers.re(
        r'^o progresso de "(?P<etapa>[^"]*)" tem "(?P<s1>[^"]*)" (?P<n1>\d+) '
        r'e "(?P<s2>[^"]*)" (?P<n2>\d+)$'
    )
)
def job_progresso_de_etapa(t8: T8State, etapa: str, s1: str, n1: str, s2: str, n2: str) -> None:
    progresso = _resposta_json(t8)["progress"][etapa]
    assert progresso[s1] == int(n1)
    assert progresso[s2] == int(n2)


@then(parsers.re(r'^o progresso de "(?P<etapa>[^"]*)" tem todos os status em 0$'))
def job_progresso_zerado(t8: T8State, etapa: str) -> None:
    progresso = _resposta_json(t8)["progress"][etapa]
    assert set(progresso) == _STATUS_ITENS
    assert all(valor == 0 for valor in progresso.values())


@then(parsers.re(r"^o progresso lista as seis etapas do pipeline$"))
def job_progresso_seis_etapas(t8: T8State) -> None:
    assert set(_resposta_json(t8)["progress"]) == _ETAPAS


@then(
    parsers.re(
        r'^o custo por provedor tem "(?P<provedor>[^"]*)" / "(?P<operacao>[^"]*)" '
        r"com (?P<unidades>\d+) unidades$"
    )
)
def job_custo_por_provedor(t8: T8State, provedor: str, operacao: str, unidades: str) -> None:
    linhas = _resposta_json(t8)["cost_by_provider"]
    achadas = [
        linha
        for linha in linhas
        if linha["provider"] == provedor and linha["operation"] == operacao
    ]
    assert len(achadas) == 1
    assert achadas[0]["units"] == int(unidades)


@then(parsers.re(r'^o corpo tem o objeto "(?P<campo>[^"]*)" do job$'))
def job_corpo_objeto_do_job(t8: T8State, run: Callable[..., Any], campo: str) -> None:
    corpo = _resposta_json(t8)
    no_banco = _le_job(t8, run, UUID(corpo["job_id"]), JobRow.counters)
    assert corpo[campo] == no_banco


# ---------- cancelamento ----------


@then(parsers.re(r'^o job "(?P<nome>[^"]*)" está "(?P<status>[^"]*)" no banco$'))
def job_status_no_banco(t8: T8State, run: Callable[..., Any], nome: str, status: str) -> None:
    assert _le_job(t8, run, _ref(t8, nome), JobRow.status) == JobStatus(status)
