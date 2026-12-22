"""Orçamento do job (spec 07, R13, R14, R15, R18, R23): steps de `orcamento.feature`."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from pytest_bdd import given, parsers, scenarios, then, when
from sqlalchemy import update

from app.core.errors import ProviderTemporaryError
from app.domain.enums import JobItemStatus, JobStatus, Step, StepOutcome
from app.domain.models import JobOptions, StepContext, StepResult
from app.repositories import provider_usage
from app.repositories.models import JobRow, ProviderUsageRow
from app.repositories.types import ProviderUsageCreate
from tests.acceptance.conftest import ScenarioState
from tests.acceptance.t7 import _banco
from tests.acceptance.t7._cobranca import MSG_ERRO, CobrancaAberta, abre_todas
from tests.acceptance.t7._worker import T7State, ate_sem_executaveis, ciclo, novo_worker
from tests.fixtures.cnpj import CnpjFactory
from tests.fixtures.t7 import lotes
from tests.fixtures.t7.handlers import BlockingHandler, ChargingHandler

scenarios("t7/orcamento.feature")

Run = Callable[..., Any]
ETAPA = r"(?P<etapa>[A-Z_]+)"
COBRANCA = r'(?P<n>\d+) unidades? de "(?P<prov>[^"]*)"/"(?P<op>[^"]*)"'
BUSCA = Step.DOMAIN_PAID
ORDEM = list(Step)


# ---------------------------------------------------------------------------------------------
# ajudantes


def _job_sem_lote(
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Run,
    *,
    status: JobStatus = JobStatus.RUNNING,
    budget: str = "10",
    options: JobOptions | None = None,
    seeded: bool = True,
    empresas: int = 0,
    chave: str | None = None,
) -> UUID:
    """Cria importação (com `empresas` empresas) e job; grava `ctx.job_id` (ou `t7.jobs[chave]`)."""

    async def _go() -> UUID:
        now = t7.deps.clock.now()
        async with fabrica() as s:
            import_id, lote = await lotes.cria_lote(s, cnpj_factory, empresas, now=now)
            job_id = await lotes.cria_job(
                s, import_id, status=status, seeded=seeded, budget=budget, options=options, now=now
            )
            await s.commit()
        t7.extra.setdefault("lote", lote)
        if chave is None:
            ctx.import_id = import_id
        return job_id

    job_id = run(_go())
    if chave is None:
        ctx.job_id = job_id
    else:
        t7.jobs[chave] = job_id
    return job_id


def _empresas(
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Run,
    nomes: list[str],
    etapa: Step | None,
    *,
    status: JobItemStatus = JobItemStatus.PENDING,
    attempt_count: int = 0,
    locked_until: Any = None,
    job_id: UUID | None = None,
) -> list[UUID]:
    """Cria empresas com esses rótulos e, se `etapa`, um item delas no job."""

    async def _go() -> list[UUID]:
        now = t7.deps.clock.now()
        async with fabrica() as s:
            _, lote = await lotes.cria_lote(s, cnpj_factory, len(nomes), now=now)
            ids = [cid for cid, _ in lote]
            if etapa is not None:
                await lotes.poe_itens(
                    s,
                    job_id or ctx.job_id,
                    ids,
                    etapa,
                    status=status,
                    attempt_count=attempt_count,
                    locked_until=locked_until,
                    now=now,
                )
            await s.commit()
        return ids

    ids = run(_go())
    for nome, cid in zip(nomes, ids, strict=True):
        t7.empresas[nome] = cid
    return ids


def _cobranca(
    t7: T7State, ctx: ScenarioState, prov: str, op: str, n: int, *, com_job: bool = True
) -> CobrancaAberta:
    c = CobrancaAberta(
        t7.deps.budget,
        job_id=ctx.job_id if com_job else None,
        provider=prov,
        operation=op,
        units=n,
    )
    t7.extra.setdefault("cobrancas", []).append(c)
    return c


def _ultima(t7: T7State) -> CobrancaAberta:
    return t7.extra["cobrancas"][-1]  # type: ignore[no-any-return]


def _job(t7: T7State, ctx: ScenarioState, run: Run) -> JobRow:
    return run(_banco.job(t7.deps.session_factory, ctx.job_id))  # type: ignore[no-any-return]


def _usos(t7: T7State, ctx: ScenarioState | None, run: Run) -> list[ProviderUsageRow]:
    job_id = ctx.job_id if ctx is not None else None
    return run(_banco.usos(t7.deps.session_factory, job_id))  # type: ignore[no-any-return]


class _Composto:
    """Handler de DOMAIN_PAID que despacha por empresa (bloqueio para uma, cobrança para outra)."""

    def __init__(self, t7: T7State) -> None:
        self.step = BUSCA
        self.bloqueio: BlockingHandler | None = None
        self.cobranca: ChargingHandler | None = None
        self.t7 = t7
        self.alfa: UUID | None = None

    def executions(self, company_id: UUID | None = None) -> int:
        partes = [p for p in (self.bloqueio, self.cobranca) if p is not None]
        return sum(p.executions(company_id) for p in partes)

    async def handle(self, ctx: StepContext) -> StepResult:
        if self.bloqueio is not None and ctx.company_id == self.alfa:
            return await self.bloqueio.handle(ctx)
        assert self.cobranca is not None
        return await self.cobranca.handle(ctx)


def _composto(t7: T7State) -> _Composto:
    atual = t7.handlers[BUSCA]
    if isinstance(atual, _Composto):
        return atual
    composto = _Composto(t7)
    t7.handlers[BUSCA] = composto
    return composto


def _buscas_pagas(t7: T7State) -> int:
    total = 0
    for h in t7.handlers.values():
        if isinstance(h, ChargingHandler):
            total += h.paid_calls
        elif isinstance(h, _Composto) and h.cobranca is not None:
            total += h.cobranca.paid_calls
    return total


def _itens_do_passo(t7: T7State, ctx: ScenarioState, run: Run, etapa: str) -> list[Any]:
    itens = run(_banco.itens(t7.deps.session_factory, ctx.job_id))
    return [i for i in itens if i.step == Step[etapa]]


def _item_da(t7: T7State, ctx: ScenarioState, run: Run, etapa: str, company_id: UUID) -> Any:
    achados = [i for i in _itens_do_passo(t7, ctx, run, etapa) if i.company_id == company_id]
    assert len(achados) == 1, f"esperava 1 item {etapa}, achei {len(achados)}"
    return achados[0]


def _sem_saldo(t7: T7State, ctx: ScenarioState, run: Run) -> UUID:
    """A empresa do item `DOMAIN_PAID` que está `WAITING_BUDGET`."""
    achados = [
        i
        for i in _itens_do_passo(t7, ctx, run, "DOMAIN_PAID")
        if i.status == JobItemStatus.WAITING_BUDGET
    ]
    assert len(achados) == 1, f"esperava 1 item sem saldo, achei {len(achados)}"
    return achados[0].company_id  # type: ignore[no-any-return]


# ---------------------------------------------------------------------------------------------
# Dado: tarifas


@given(
    parsers.re(
        r'a tarifa vigente de "(?P<valor>[^"]*)" dólar por unidade para o provedor '
        r'"(?P<prov>[^"]*)", operação "(?P<op>[^"]*)"'
    )
)
def _dado_tarifa_vigente(valor: str, prov: str, op: str, t7: T7State) -> None:
    hoje = t7.deps.clock.now().date()
    assert t7.deps.tariffs.unit_cost(prov, op, hoje) == Decimal(valor)


@given(
    parsers.re(
        r'a tarifa de "(?P<valor>[^"]*)" dólar para "(?P<prov>[^"]*)"/"(?P<op>[^"]*)" '
        r"vigente a partir de amanhã"
    )
)
def _dado_tarifa_amanha(valor: str, prov: str, op: str, t7: T7State) -> None:
    amanha = (t7.deps.clock.now() + timedelta(days=1)).date()
    assert t7.deps.tariffs.unit_cost(prov, op, amanha) == Decimal(valor)


# ---------------------------------------------------------------------------------------------
# Dado: jobs


@given(
    parsers.re(r'um job (?P<estado>(?!RUNNING\b)[A-Z_]+) com orçamento de "(?P<valor>[^"]*)" dólar')
)
def _dado_job_estado(
    estado: str,
    valor: str,
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Run,
) -> None:
    _job_sem_lote(t7, ctx, fabrica, cnpj_factory, run, status=JobStatus[estado], budget=valor)


@given(
    parsers.re(
        r'um job RUNNING com orçamento de "(?P<valor>[^"]*)" dólar e "(?P<gasto>[^"]*)" já gasto'
    )
)
def _dado_job_com_gasto(
    valor: str,
    gasto: str,
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Run,
) -> None:
    job_id = _job_sem_lote(t7, ctx, fabrica, cnpj_factory, run, budget=valor)

    async def _go() -> None:
        async with fabrica() as s:
            await s.execute(
                update(JobRow).where(JobRow.id == job_id).values(spent_usd=Decimal(gasto))
            )
            await s.commit()

    run(_go())


@given(parsers.re(r'um job RUNNING com busca habilitada e orçamento de "(?P<valor>[^"]*)" dólar'))
def _dado_job_com_busca(
    valor: str,
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Run,
) -> None:
    _job_sem_lote(
        t7,
        ctx,
        fabrica,
        cnpj_factory,
        run,
        budget=valor,
        options=JobOptions(search_enabled=True),
    )


@given(
    parsers.re(
        r"um job PAUSED_BUDGET com 1 item DOMAIN_PAID PENDING e 1 item VALIDATE_FREE PENDING"
    )
)
def _dado_pausado_dois_itens(
    t7: T7State, ctx: ScenarioState, fabrica: Any, cnpj_factory: CnpjFactory, run: Run
) -> None:
    _job_sem_lote(
        t7,
        ctx,
        fabrica,
        cnpj_factory,
        run,
        status=JobStatus.PAUSED_BUDGET,
        options=JobOptions(search_enabled=True),
    )
    _empresas(t7, ctx, fabrica, cnpj_factory, run, ["pago"], Step.DOMAIN_PAID)
    _empresas(t7, ctx, fabrica, cnpj_factory, run, ["gratis"], Step.VALIDATE_FREE)


@given(
    parsers.re(
        r"um job PAUSED_BUDGET com verificação de e-mail habilitada e 1 item VALIDATE_FREE PENDING"
    )
)
def _dado_pausado_validate_free(
    t7: T7State, ctx: ScenarioState, fabrica: Any, cnpj_factory: CnpjFactory, run: Run
) -> None:
    _job_sem_lote(
        t7,
        ctx,
        fabrica,
        cnpj_factory,
        run,
        status=JobStatus.PAUSED_BUDGET,
        options=JobOptions(email_verification_enabled=True),
    )
    ids = _empresas(t7, ctx, fabrica, cnpj_factory, run, ["empresa"], Step.VALIDATE_FREE)
    assert t7.empresas["empresa"] == ids[0]


@given("um job PAUSED_BUDGET apenas com itens de etapas pagas em WAITING_BUDGET")
def _dado_pausado_so_pagos(
    t7: T7State, ctx: ScenarioState, fabrica: Any, cnpj_factory: CnpjFactory, run: Run
) -> None:
    _job_sem_lote(
        t7,
        ctx,
        fabrica,
        cnpj_factory,
        run,
        status=JobStatus.PAUSED_BUDGET,
        options=JobOptions(search_enabled=True),
    )
    _empresas(
        t7,
        ctx,
        fabrica,
        cnpj_factory,
        run,
        ["a", "b"],
        Step.DOMAIN_PAID,
        status=JobItemStatus.WAITING_BUDGET,
    )


@given("outro job QUEUED")
def _dado_outro_job(
    t7: T7State, ctx: ScenarioState, fabrica: Any, cnpj_factory: CnpjFactory, run: Run
) -> None:
    _job_sem_lote(
        t7,
        ctx,
        fabrica,
        cnpj_factory,
        run,
        status=JobStatus.QUEUED,
        seeded=False,
        empresas=1,
        chave="outro",
    )


@given(parsers.re(r"um job PAUSED_BUDGET com saldo disponível e itens em WAITING_BUDGET"))
def _dado_pausado_com_saldo(
    t7: T7State, ctx: ScenarioState, fabrica: Any, cnpj_factory: CnpjFactory, run: Run
) -> None:
    _job_sem_lote(
        t7,
        ctx,
        fabrica,
        cnpj_factory,
        run,
        status=JobStatus.PAUSED_BUDGET,
        budget="1.00",
        options=JobOptions(search_enabled=True),
    )
    _empresas(
        t7,
        ctx,
        fabrica,
        cnpj_factory,
        run,
        ["a", "b"],
        Step.DOMAIN_PAID,
        status=JobItemStatus.WAITING_BUDGET,
    )


@given(
    parsers.re(
        r"um job PAUSED_BUDGET, totalmente semeado, com 1 item DOMAIN_PAID RUNNING com prazo de "
        r"posse vencido há 1 segundo e 1 tentativa contada"
    )
)
def _dado_pausado_posse_vencida(
    t7: T7State, ctx: ScenarioState, fabrica: Any, cnpj_factory: CnpjFactory, run: Run
) -> None:
    _job_sem_lote(
        t7,
        ctx,
        fabrica,
        cnpj_factory,
        run,
        status=JobStatus.PAUSED_BUDGET,
        options=JobOptions(search_enabled=True),
    )
    _empresas(
        t7,
        ctx,
        fabrica,
        cnpj_factory,
        run,
        ["empresa"],
        Step.DOMAIN_PAID,
        status=JobItemStatus.RUNNING,
        attempt_count=1,
        locked_until=t7.deps.clock.now() - timedelta(seconds=1),
    )


@given(
    parsers.re(
        r'um job RUNNING com "(?P<res>[^"]*)" reservado, "(?P<gasto>[^"]*)" gasto e nenhuma '
        r"tarefa em execução"
    )
)
def _dado_job_reservado(
    res: str,
    gasto: str,
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Run,
) -> None:
    job_id = _job_sem_lote(t7, ctx, fabrica, cnpj_factory, run, budget="1.00")

    async def _go() -> None:
        async with fabrica() as s:
            await s.execute(
                update(JobRow)
                .where(JobRow.id == job_id)
                .values(reserved_usd=Decimal(res), spent_usd=Decimal(gasto))
            )
            await s.commit()

    run(_go())


@given(
    parsers.re(
        r'(?P<n>\d+) linhas de uso do provedor desse job com custo estimado "(?P<custo>[^"]*)" '
        r"e custo real nulo"
    )
)
def _dado_usos_orfaos(
    n: str, custo: str, t7: T7State, ctx: ScenarioState, fabrica: Any, run: Run
) -> None:
    async def _go() -> None:
        async with fabrica() as s:
            for _ in range(int(n)):
                await provider_usage.record_usage(
                    s,
                    ProviderUsageCreate(
                        job_id=ctx.job_id,
                        provider="fake-search",
                        operation="search",
                        units=1,
                        estimated_cost_usd=Decimal(custo),
                    ),
                    now=t7.deps.clock.now(),
                )
            await s.commit()

    run(_go())
    t7.antes["usos"] = len(_usos(t7, None, run))


# ---------------------------------------------------------------------------------------------
# Dado: empresas e etapas (R15)


@given(
    parsers.re(
        r'as empresas "(?P<a>[^"]*)" e "(?P<b>[^"]*)", cuja etapa DOMAIN_FREE propõe a etapa '
        r"DOMAIN_PAID"
    )
)
def _dado_empresas_domain_free_pago(
    a: str,
    b: str,
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Run,
) -> None:
    ids = _empresas(t7, ctx, fabrica, cnpj_factory, run, [a, b], Step.DOMAIN_FREE)
    for cid in ids:
        t7.handlers[Step.DOMAIN_FREE].script(
            StepResult(outcome=StepOutcome.DONE, next_step=Step.DOMAIN_PAID), company_id=cid
        )


@given(parsers.re(r'a empresa "(?P<nome>[^"]*)", cuja etapa DOMAIN_FREE propõe a etapa CONTACTS'))
def _dado_empresa_domain_free_contacts(
    nome: str,
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Run,
) -> None:
    (cid,) = _empresas(t7, ctx, fabrica, cnpj_factory, run, [nome], Step.DOMAIN_FREE)
    t7.handlers[Step.DOMAIN_FREE].script(
        StepResult(outcome=StepOutcome.DONE, next_step=Step.CONTACTS), company_id=cid
    )


@given(
    parsers.re(
        r"que a etapa DOMAIN_PAID abre uma cobrança de 1 unidade de "
        r'"(?P<prov>[^"]*)"/"(?P<op>[^"]*)" antes de cada busca'
    )
)
def _dado_etapa_cobra(prov: str, op: str, t7: T7State) -> None:
    t7.handlers[BUSCA] = ChargingHandler(
        BUSCA,
        t7.deps.budget,
        provider=prov,
        operation=op,
        default=StepResult(outcome=StepOutcome.DONE, next_step=Step.CONTACTS),
        medidor=t7.medidor,
    )


@given(parsers.re(r"(?P<n>\d+) empresas com o item DOMAIN_PAID PENDING"))
def _dado_n_empresas_pagas(
    n: str, t7: T7State, ctx: ScenarioState, fabrica: Any, cnpj_factory: CnpjFactory, run: Run
) -> None:
    _empresas(
        t7, ctx, fabrica, cnpj_factory, run, [f"e{i}" for i in range(int(n))], Step.DOMAIN_PAID
    )


@given(parsers.re(r'as empresas "(?P<a>[^"]*)" e "(?P<b>[^"]*)" com o item DOMAIN_PAID PENDING'))
def _dado_duas_empresas_pagas(
    a: str,
    b: str,
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Run,
) -> None:
    _empresas(t7, ctx, fabrica, cnpj_factory, run, [a, b], Step.DOMAIN_PAID)


@given(
    parsers.re(
        r'que a etapa DOMAIN_PAID de "(?P<nome>[^"]*)" fica em execução até ser liberada e então '
        r"falha de forma temporária, sem abrir cobrança"
    )
)
def _dado_alfa_bloqueia(nome: str, t7: T7State) -> None:
    composto = _composto(t7)
    alfa = t7.empresas[nome]
    composto.alfa = alfa
    composto.bloqueio = BlockingHandler(BUSCA, only={alfa}, medidor=t7.medidor)
    composto.bloqueio.script(ProviderTemporaryError("falha do teste"), company_id=alfa)


@given(
    parsers.re(
        r'que a etapa DOMAIN_PAID de "(?P<nome>[^"]*)" abre uma cobrança de 1 unidade de '
        r'"(?P<prov>[^"]*)"/"(?P<op>[^"]*)"'
    )
)
def _dado_beta_cobra(nome: str, prov: str, op: str, t7: T7State) -> None:
    composto = _composto(t7)
    composto.cobranca = ChargingHandler(
        BUSCA,
        t7.deps.budget,
        provider=prov,
        operation=op,
        default=StepResult(outcome=StepOutcome.DONE, next_step=Step.CONTACTS),
        medidor=t7.medidor,
    )


# ---------------------------------------------------------------------------------------------
# Dado/Quando: cobrança aberta


@given(parsers.re(rf"uma cobrança aberta de {COBRANCA}"))
def _dado_cobranca_aberta(
    n: str, prov: str, op: str, t7: T7State, ctx: ScenarioState, run: Run
) -> None:
    run(_cobranca(t7, ctx, prov, op, int(n)).abre())
    assert _ultima(t7).aceita


@when(parsers.re(rf"uma cobrança de {COBRANCA} é aberta para o job"))
def _quando_abre(n: str, prov: str, op: str, t7: T7State, ctx: ScenarioState, run: Run) -> None:
    run(_cobranca(t7, ctx, prov, op, int(n)).abre())


@when(parsers.re(rf"uma cobrança de {COBRANCA} é aberta sem job e termina sem erro"))
def _quando_abre_sem_job(
    n: str, prov: str, op: str, t7: T7State, ctx: ScenarioState, run: Run
) -> None:
    c = _cobranca(t7, ctx, prov, op, int(n), com_job=False)
    run(c.abre())
    run(c.termina())
    assert c.erro_de_entrada is None
    assert c.erro_do_bloco is None


@when(
    parsers.re(
        rf"(?P<k>\d+) tarefas abrem ao mesmo tempo uma cobrança de {COBRANCA} e a mantêm aberta"
    )
)
def _quando_abre_varias(
    k: str, n: str, prov: str, op: str, t7: T7State, ctx: ScenarioState, run: Run
) -> None:
    cobrancas = [_cobranca(t7, ctx, prov, op, int(n)) for _ in range(int(k))]
    abre_todas(run, cobrancas)


@when("o bloco da cobrança termina sem erro")
def _quando_termina_sem_erro(t7: T7State, run: Run) -> None:
    run(_ultima(t7).termina())


@when(
    parsers.re(
        r'o bloco informa o uso de (?P<n>\d+) unidades? com custo real "(?P<custo>[^"]*)" e '
        r"termina sem erro"
    )
)
def _quando_uso_com_custo(n: str, custo: str, t7: T7State, run: Run) -> None:
    c = _ultima(t7)
    c.define_acao("uso", units=int(n), custo=Decimal(custo))
    run(c.termina())


@when(parsers.re(r"o bloco informa o uso de (?P<n>\d+) unidades? e termina sem erro"))
def _quando_uso_sem_custo(n: str, t7: T7State, run: Run) -> None:
    c = _ultima(t7)
    c.define_acao("uso", units=int(n))
    run(c.termina())


@when("o bloco da cobrança termina com erro sem informar uso")
def _quando_erro_sem_uso(t7: T7State, run: Run) -> None:
    c = _ultima(t7)
    c.define_acao("erro")
    run(c.termina())


@when(parsers.re(r"o bloco informa o uso de (?P<n>\d+) unidades? e termina com erro"))
def _quando_uso_e_erro(n: str, t7: T7State, run: Run) -> None:
    c = _ultima(t7)
    c.define_acao("uso", units=int(n), erro_depois=True)
    run(c.termina())


@when("a tarefa que abriu a cobrança é cancelada")
def _quando_cancela(t7: T7State, run: Run) -> None:
    run(_ultima(t7).cancela())


# ---------------------------------------------------------------------------------------------
# Quando: worker


@when("o worker processa o job até não haver mais itens executáveis")
def _quando_ate_sem_executaveis(t7: T7State, run: Run) -> None:
    ate_sem_executaveis(run, t7)


@when(
    parsers.re(
        r'o worker executa os dois itens e a etapa de "(?P<nome>[^"]*)" é liberada depois de o '
        r"job ficar PAUSED_BUDGET"
    )
)
def _quando_dois_itens_com_liberacao(nome: str, t7: T7State, ctx: ScenarioState, run: Run) -> None:
    worker = novo_worker(run, t7)
    run(worker.run_cycle())

    async def _espera_pausa() -> None:
        for _ in range(1_000):
            job = await _banco.job(t7.deps.session_factory, ctx.job_id)
            if job.status == JobStatus.PAUSED_BUDGET:
                return
            await asyncio.sleep(0.005)
        raise AssertionError("o job não ficou PAUSED_BUDGET")

    run(_espera_pausa())
    composto = _composto(t7)
    assert composto.bloqueio is not None
    composto.bloqueio.release.set()
    run(worker.drain())


@when("um novo worker inicia")
def _quando_novo_worker(t7: T7State, run: Run) -> None:
    novo_worker(run, t7)


# ---------------------------------------------------------------------------------------------
# Então: cobrança


@then(parsers.re(r'a cobrança é aceita com custo estimado "(?P<custo>[^"]*)"'))
def _entao_aceita(custo: str, t7: T7State) -> None:
    c = _ultima(t7)
    assert c.erro_de_entrada is None, f"recusada: {c.erro_de_entrada!r}"
    assert c.charge is not None
    assert c.charge.estimated_cost_usd == Decimal(custo)


@then(parsers.re(r'a cobrança (?:é recusada|falha) com o erro "(?P<codigo>[^"]*)"'))
def _entao_recusada(codigo: str, t7: T7State) -> None:
    erro = _ultima(t7).erro_de_entrada
    assert erro is not None, "a cobrança foi aceita"
    assert getattr(erro, "code", None) == codigo


@then(parsers.re(r"exatamente (?P<n>\d+) cobranças são aceitas"))
def _entao_n_aceitas(n: str, t7: T7State) -> None:
    assert sum(1 for c in t7.extra["cobrancas"] if c.aceita) == int(n)


@then(parsers.re(r'(?P<n>\d+) cobranças são recusadas com o erro "(?P<codigo>[^"]*)"'))
def _entao_n_recusadas(n: str, codigo: str, t7: T7State) -> None:
    recusadas = [c for c in t7.extra["cobrancas"] if c.erro_de_entrada is not None]
    assert len(recusadas) == int(n)
    assert all(getattr(c.erro_de_entrada, "code", None) == codigo for c in recusadas)


@then(parsers.re(r'enquanto a cobrança está aberta o valor reservado do job é "(?P<valor>[^"]*)"'))
def _entao_enquanto_reservado(valor: str, t7: T7State, ctx: ScenarioState, run: Run) -> None:
    assert _job(t7, ctx, run).reserved_usd == Decimal(valor)


@then(
    parsers.re(
        r"enquanto a cobrança está aberta existe (?P<n>\d+) linha de uso do provedor com custo "
        r"real nulo"
    )
)
def _entao_enquanto_uso_nulo(n: str, t7: T7State, ctx: ScenarioState, run: Run) -> None:
    abertas = [u for u in _usos(t7, ctx, run) if u.actual_cost_usd is None]
    assert len(abertas) == int(n)


@then(parsers.re(r"existem (?P<n>\d+) linhas de uso do provedor"))
def _entao_n_usos(n: str, t7: T7State, ctx: ScenarioState, run: Run) -> None:
    assert len(_usos(t7, ctx, run)) == int(n)


def _um_uso(t7: T7State, ctx: ScenarioState, run: Run, *, com_job: bool = True) -> ProviderUsageRow:
    usos = _usos(t7, ctx if com_job else None, run)
    assert len(usos) == 1, f"esperava 1 linha de uso, achei {len(usos)}"
    return usos[0]


@then(
    parsers.re(
        r'o uso do provedor registra "(?P<prov>[^"]*)", "(?P<op>[^"]*)", (?P<n>\d+) unidades?, '
        r'custo estimado "(?P<est>[^"]*)" e custo real "(?P<real>[^"]*)"'
    )
)
def _entao_uso_completo(
    prov: str, op: str, n: str, est: str, real: str, t7: T7State, ctx: ScenarioState, run: Run
) -> None:
    u = _um_uso(t7, ctx, run)
    assert (u.provider, u.operation, u.units) == (prov, op, int(n))
    assert u.estimated_cost_usd == Decimal(est)
    assert u.actual_cost_usd == Decimal(real)


@then(
    parsers.re(
        r'o uso do provedor registra custo estimado "(?P<est>[^"]*)" e custo real "(?P<real>[^"]*)"'
    )
)
def _entao_uso_custos(est: str, real: str, t7: T7State, ctx: ScenarioState, run: Run) -> None:
    u = _um_uso(t7, ctx, run)
    assert u.estimated_cost_usd == Decimal(est)
    assert u.actual_cost_usd == Decimal(real)


@then(parsers.re(r'o uso do provedor registra (?P<n>\d+) unidades? e custo real "(?P<real>[^"]*)"'))
def _entao_uso_unidades(n: str, real: str, t7: T7State, ctx: ScenarioState, run: Run) -> None:
    u = _um_uso(t7, ctx, run)
    assert u.units == int(n)
    assert u.actual_cost_usd == Decimal(real)


@then(
    parsers.re(
        r'o uso do provedor registra (?P<n>\d+) unidades?, custo real "(?P<real>[^"]*)" e nenhum '
        r"job"
    )
)
def _entao_uso_sem_job(n: str, real: str, t7: T7State, ctx: ScenarioState, run: Run) -> None:
    u = _um_uso(t7, ctx, run, com_job=False)
    assert u.units == int(n)
    assert u.actual_cost_usd == Decimal(real)
    assert u.job_id is None


@then("uma nova cobrança de 1 unidade é aceita")
def _entao_nova_cobranca(t7: T7State, ctx: ScenarioState, run: Run) -> None:
    anterior = _ultima(t7)
    nova = _cobranca(t7, ctx, anterior.provider, anterior.operation, 1)
    run(nova.abre())
    assert nova.erro_de_entrada is None, f"recusada: {nova.erro_de_entrada!r}"


@then("o erro original é propagado")
def _entao_erro_propagado(t7: T7State) -> None:
    erro = _ultima(t7).erro_do_bloco
    assert isinstance(erro, RuntimeError)
    assert str(erro) == MSG_ERRO


# ---------------------------------------------------------------------------------------------
# Então: R15 (pausa por orçamento)


@then(parsers.re(r"exatamente (?P<n>\d+) busca paga foi feita"))
def _entao_busca_paga(n: str, t7: T7State) -> None:
    assert _buscas_pagas(t7) == int(n)


@then("nenhuma busca paga foi feita")
def _entao_nenhuma_busca(t7: T7State) -> None:
    assert _buscas_pagas(t7) == 0


@then(
    parsers.re(
        rf"o item {ETAPA} da empresa que ficou sem saldo está WAITING_BUDGET com o código "
        r'"(?P<codigo>[^"]*)"'
    )
)
def _entao_sem_saldo_waiting(
    etapa: str, codigo: str, t7: T7State, ctx: ScenarioState, run: Run
) -> None:
    item = _item_da(t7, ctx, run, etapa, _sem_saldo(t7, ctx, run))
    assert item.status == JobItemStatus.WAITING_BUDGET
    assert item.error_code == codigo


@then("a empresa que ficou sem saldo não tem item posterior a DOMAIN_PAID")
def _entao_sem_posterior(t7: T7State, ctx: ScenarioState, run: Run) -> None:
    cid = _sem_saldo(t7, ctx, run)
    itens = run(_banco.itens(t7.deps.session_factory, ctx.job_id))
    posteriores = [
        i for i in itens if i.company_id == cid and ORDEM.index(i.step) > ORDEM.index(BUSCA)
    ]
    assert posteriores == []


@then(parsers.re(r'os itens (?P<a>[A-Z_]+) e (?P<b>[A-Z_]+) de "(?P<nome>[^"]*)" ficam DONE'))
def _entao_itens_da_empresa_done(
    a: str, b: str, nome: str, t7: T7State, ctx: ScenarioState, run: Run
) -> None:
    for etapa in (a, b):
        assert _item_da(t7, ctx, run, etapa, t7.empresas[nome]).status == JobItemStatus.DONE


@then(parsers.re(r"o valor gasto do job não ultrapassa \"(?P<valor>[^\"]*)\""))
def _entao_gasto_limite(valor: str, t7: T7State, ctx: ScenarioState, run: Run) -> None:
    assert _job(t7, ctx, run).spent_usd <= Decimal(valor)


@then(parsers.re(r"a etapa DOMAIN_PAID foi executada (?P<n>\d+) vez(?:es)?"))
def _entao_busca_executada(n: str, t7: T7State) -> None:
    assert t7.handlers[BUSCA].executions() == int(n)


@then(parsers.re(r'a etapa DOMAIN_PAID foi executada (?P<n>\d+) vez(?:es)? para "(?P<nome>[^"]*)"'))
def _entao_busca_executada_empresa(n: str, nome: str, t7: T7State) -> None:
    assert t7.handlers[BUSCA].executions(t7.empresas[nome]) == int(n)


@then(parsers.re(r"os (?P<n>\d+) itens DOMAIN_PAID estão WAITING_BUDGET"))
def _entao_n_itens_waiting(n: str, t7: T7State, ctx: ScenarioState, run: Run) -> None:
    itens = _itens_do_passo(t7, ctx, run, "DOMAIN_PAID")
    assert len(itens) == int(n)
    assert all(i.status == JobItemStatus.WAITING_BUDGET for i in itens)


@then("a reserva devolve apenas o item VALIDATE_FREE")
def _entao_reserva_so_gratis(t7: T7State) -> None:
    assert [i.step for i in t7.claimed] == [Step.VALIDATE_FREE]


@then(parsers.re(r"o item DOMAIN_PAID está WAITING_BUDGET"))
def _entao_item_waiting(t7: T7State, ctx: ScenarioState, run: Run) -> None:
    itens = _itens_do_passo(t7, ctx, run, "DOMAIN_PAID")
    assert len(itens) == 1
    assert itens[0].status == JobItemStatus.WAITING_BUDGET


@then(
    parsers.re(
        r'o item DOMAIN_PAID de "(?P<nome>[^"]*)" está WAITING_BUDGET com o código '
        r'"(?P<codigo>[^"]*)"'
    )
)
def _entao_item_de_waiting_codigo(
    nome: str, codigo: str, t7: T7State, ctx: ScenarioState, run: Run
) -> None:
    item = _item_da(t7, ctx, run, "DOMAIN_PAID", t7.empresas[nome])
    assert item.status == JobItemStatus.WAITING_BUDGET
    assert item.error_code == codigo


@then(parsers.re(r'o item DOMAIN_PAID de "(?P<nome>[^"]*)" está WAITING_BUDGET'))
def _entao_item_de_waiting(nome: str, t7: T7State, ctx: ScenarioState, run: Run) -> None:
    item = _item_da(t7, ctx, run, "DOMAIN_PAID", t7.empresas[nome])
    assert item.status == JobItemStatus.WAITING_BUDGET


@then(parsers.re(r"o outro job fica RUNNING"))
def _entao_outro_job_running(t7: T7State, run: Run) -> None:
    job = run(_banco.job(t7.deps.session_factory, t7.jobs["outro"]))
    assert job.status == JobStatus.RUNNING


@then("os itens em WAITING_BUDGET não são executados")
def _entao_waiting_intactos(t7: T7State, ctx: ScenarioState, run: Run) -> None:
    itens = _itens_do_passo(t7, ctx, run, "DOMAIN_PAID")
    assert itens
    assert all(i.status == JobItemStatus.WAITING_BUDGET for i in itens)
    assert t7.handlers[BUSCA].executions() == 0


# ---------------------------------------------------------------------------------------------
# Então: R23


@then(
    parsers.re(
        r'as (?P<n>\d+) linhas de uso ficam com custo real "(?P<custo>[^"]*)" e o desfecho '
        r'"(?P<desfecho>[^"]*)"'
    )
)
def _entao_usos_orfaos(
    n: str, custo: str, desfecho: str, t7: T7State, ctx: ScenarioState, run: Run
) -> None:
    usos = _usos(t7, ctx, run)
    assert len(usos) == int(n)
    for u in usos:
        assert u.actual_cost_usd == Decimal(custo)
        assert u.metadata_minimized["outcome"] == desfecho


@then("nenhuma linha de uso nova foi criada")
def _entao_sem_usos_novos(t7: T7State, run: Run) -> None:
    assert len(_usos(t7, None, run)) == t7.antes["usos"]


# `ciclo` é usado pelos cenários que chamam "o worker executa um ciclo" (step comum).
__all__ = ["ciclo"]
