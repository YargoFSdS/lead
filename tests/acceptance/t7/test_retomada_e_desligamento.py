"""Steps da T7-10: retomada após queda e desligamento gracioso (spec 07 §7.8, R22 a R24).

Os steps que falam de "o worker" usam a classe `Worker` direto (`_worker.py`). Esperas por
handlers bloqueados usam `espera`, sem relógio. O prazo real de 30 s não cabe no teste: onde o
cenário diz que ele se esgota, o teste injeta 0,01 s (convenção 11 do plano). Quem bloqueia é
`_Bloqueio`, que anota o cancelamento (o `BlockingHandler` dos fixtures não anota).
"""

from __future__ import annotations

import asyncio
import json
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from pytest_bdd import given, parsers, scenarios, then, when
from sqlalchemy import update

from app.domain.constants import SHUTDOWN_GRACE_SECONDS
from app.domain.enums import JobItemStatus, Step
from app.domain.models import JobOptions, StepContext, StepResult
from app.repositories import job_items
from app.repositories.models import CompanyRow
from app.worker.runner import Worker
from tests.acceptance.conftest import ScenarioState
from tests.acceptance.t7 import _banco
from tests.acceptance.t7._worker import (
    T7State,
    ate_o_fim,
    ciclo,
    espera,
    novo_worker,
    semeia_por_completo,
)
from tests.fixtures.cnpj import CnpjFactory
from tests.fixtures.t7 import lotes
from tests.fixtures.t7.ambiente import monta_deps
from tests.fixtures.t7.handlers import BlockingHandler, ChargingHandler

scenarios("t7/retomada_e_desligamento.feature")

PRAZO_INJETADO = 0.01
POSSE_EXPIRADA = timedelta(seconds=421)


class _Bloqueio(BlockingHandler):
    """`BlockingHandler` que conta os cancelamentos (R22: "a etapa é cancelada")."""

    def __init__(self, step: Step, *, medidor: Any) -> None:
        super().__init__(step, medidor=medidor)
        self.cancelled = 0

    async def _body(self, ctx: StepContext) -> StepResult:
        try:
            return await super()._body(ctx)
        except asyncio.CancelledError:
            self.cancelled += 1
            raise


# ---------------------------------------------------------------------------------------------
# ajudantes


def _ajusta_deps(t7: T7State, fabrica: Any, **settings: Any) -> None:
    t7.deps = monta_deps(t7.deps, fabrica=fabrica, tariffs=t7.deps.tariffs, **settings)


def _lote(
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Callable[..., Any],
    n: int,
) -> list[tuple[UUID, str]]:
    async def _go() -> tuple[UUID, list[tuple[UUID, str]]]:
        async with fabrica() as s:
            resultado = await lotes.cria_lote(s, cnpj_factory, n, now=t7.deps.clock.now())
            await s.commit()
        return resultado

    ctx.import_id, empresas = run(_go())
    t7.extra["lote"] = empresas
    return empresas


def _cria_job(
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    run: Callable[..., Any],
    *,
    seeded: bool = False,
    options: JobOptions | None = None,
    itens: list[tuple[UUID, Step]] | None = None,
) -> UUID:
    async def _go() -> UUID:
        now = t7.deps.clock.now()
        async with fabrica() as s:
            job_id = await lotes.cria_job(s, ctx.import_id, seeded=seeded, options=options, now=now)
            for empresa, passo in itens or []:
                await lotes.poe_itens(s, job_id, [empresa], passo, now=now)
            await s.commit()
        return job_id

    ctx.job_id = run(_go())
    return ctx.job_id


def _itens(fabrica: Any, run: Callable[..., Any], job_id: UUID) -> list[Any]:
    return list(run(_banco.itens(fabrica, job_id)))


def _reserva(
    t7: T7State, fabrica: Any, run: Callable[..., Any], job_id: UUID, limite: int
) -> list[Any]:
    async def _go() -> list[Any]:
        async with fabrica() as s:
            itens = await job_items.claim_items(
                s, now=t7.deps.clock.now(), limit=limite, job_id=job_id
            )
            await s.commit()
        return list(itens)

    return run(_go())


def _item_do_passo(fabrica: Any, run: Callable[..., Any], job_id: UUID, passo: Step) -> Any:
    achados = [i for i in _itens(fabrica, run, job_id) if i.step == passo]
    assert len(achados) == 1, f"esperava 1 item de {passo.value}, achei {len(achados)}"
    return achados[0]


def _bloqueia_registry(t7: T7State, fabrica: Any, n: int) -> _Bloqueio:
    handler = _Bloqueio(Step.REGISTRY, medidor=t7.medidor)
    t7.handlers[Step.REGISTRY] = handler
    _ajusta_deps(t7, fabrica, max_company_concurrency=n)
    t7.extra["n_em_execucao"] = n
    t7.extra["em_execucao"] = lambda: handler.started == n
    return handler


def _bloqueio(t7: T7State) -> _Bloqueio:
    handler = t7.handlers[Step.REGISTRY]
    assert isinstance(handler, _Bloqueio)
    return handler


def _em_execucao(t7: T7State, run: Callable[..., Any]) -> Worker:
    """Sobe o worker (se não subiu), dispara o ciclo e espera as etapas bloqueadas entrarem."""
    if t7.worker is None:
        worker = novo_worker(run, t7)
        run(worker.run_cycle())
        espera(run, t7.extra["em_execucao"])
    assert t7.worker is not None
    return t7.worker


def _confere_devolvido(item: Any, status: str) -> None:
    assert item.status == JobItemStatus[status]
    assert item.attempt_count == 0
    assert item.locked_until is None


# ---------------------------------------------------------------------------------------------
# Dado — R23 (retomada)


@given("um job gratuito RUNNING sobre o lote")
def _dado_job_sobre_o_lote(
    t7: T7State, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any]
) -> None:
    _cria_job(t7, ctx, fabrica, run)


@given("um worker que cai de forma abrupta depois de concluir 12 itens, deixando 3 itens RUNNING")
def _dado_queda_com_12_concluidos(
    t7: T7State, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any]
) -> None:
    _ajusta_deps(t7, fabrica, max_company_concurrency=1)
    semeia_por_completo(run, t7, ctx.job_id)
    novo_worker(run, t7)
    for _ in range(12):
        ciclo(run, t7)
    concluidos = [i.id for i in _itens(fabrica, run, ctx.job_id) if i.status == JobItemStatus.DONE]
    assert len(concluidos) == 12
    interrompidos = _reserva(t7, fabrica, run, ctx.job_id, 3)
    assert len(interrompidos) == 3
    t7.extra["concluidos"] = concluidos
    t7.extra["interrompidos"] = [i.id for i in interrompidos]
    t7.worker = None  # o worker cai: é abandonado sem shutdown


@given(
    "um worker que cai depois de a etapa REGISTRY terminar e antes de o item ser gravado como DONE"
)
def _dado_queda_antes_da_gravacao(
    t7: T7State, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any]
) -> None:
    semeia_por_completo(run, t7, ctx.job_id)
    reservados = _reserva(t7, fabrica, run, ctx.job_id, 1)
    assert len(reservados) == 1
    item = reservados[0]
    contexto = StepContext(
        job_id=ctx.job_id,
        job_item_id=item.id,
        company_id=item.company_id,
        step=Step.REGISTRY,
        options=item.options,
        attempt=item.attempt,
    )
    run(t7.handlers[Step.REGISTRY].handle(contexto))  # a etapa roda; o item nunca é gravado


@given(
    "um job gratuito RUNNING com 5 itens PENDING e 1 item RUNNING com posse válida de outro worker"
)
def _dado_pendentes_e_posse_alheia(
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Callable[..., Any],
) -> None:
    # um único ciclo precisa disparar os 5 itens: concorrência ≥ 5 só neste cenário
    t7.deps = replace(
        t7.deps, settings=t7.deps.settings.model_copy(update={"max_company_concurrency": 5})
    )
    empresas = _lote(t7, ctx, fabrica, cnpj_factory, run, 6)
    pendentes = [cid for cid, _ in empresas[:5]]
    alheia = empresas[5][0]

    async def _go() -> UUID:
        now = t7.deps.clock.now()
        async with fabrica() as s:
            job_id = await lotes.cria_job(s, ctx.import_id, seeded=True, now=now)
            await lotes.poe_itens(s, job_id, pendentes, Step.REGISTRY, now=now)
            await lotes.poe_itens(
                s,
                job_id,
                [alheia],
                Step.REGISTRY,
                status=JobItemStatus.RUNNING,
                attempt_count=1,
                locked_until=now + timedelta(seconds=300),
                now=now,
            )
            await s.commit()
        return job_id

    ctx.job_id = run(_go())
    item = run(_banco.item(fabrica, ctx.job_id, alheia, Step.REGISTRY))
    t7.extra["pendentes"] = pendentes
    t7.extra["alheia"] = alheia
    t7.antes["alheio"] = (item.status, item.locked_until, item.attempt_count)


# ---------------------------------------------------------------------------------------------
# Dado — R22 (desligamento)


@given(parsers.re(r"(?P<n>\d+) etapas? em execução que terminam em 5 segundos"))
def _dado_etapas_que_terminam(n: str, t7: T7State, fabrica: Any, run: Callable[..., Any]) -> None:
    _bloqueia_registry(t7, fabrica, int(n))


@given("SHUTDOWN_GRACE_SECONDS igual a 30")
def _dado_prazo_de_desligamento() -> None:
    assert SHUTDOWN_GRACE_SECONDS == 30


@given("1 etapa em execução que não termina")
def _dado_etapa_que_nao_termina(t7: T7State, fabrica: Any) -> None:
    _bloqueia_registry(t7, fabrica, 1)


@given("um job gratuito RUNNING com 1 etapa em execução que não termina")
def _dado_job_com_etapa_que_nao_termina(
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Callable[..., Any],
) -> None:
    empresas = _lote(t7, ctx, fabrica, cnpj_factory, run, 1)
    t7.empresas["empresa"] = empresas[0][0]
    _cria_job(t7, ctx, fabrica, run)
    _bloqueia_registry(t7, fabrica, 1)


@given("um job RUNNING com busca habilitada e 1 etapa DOMAIN_PAID em execução com cobrança aberta")
def _dado_cobranca_aberta(
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Callable[..., Any],
) -> None:
    empresas = _lote(t7, ctx, fabrica, cnpj_factory, run, 1)
    cid = empresas[0][0]
    t7.empresas["empresa"] = cid
    _cria_job(
        t7,
        ctx,
        fabrica,
        run,
        seeded=True,
        options=JobOptions(search_enabled=True),
        itens=[(cid, Step.DOMAIN_PAID)],
    )
    handler = ChargingHandler(
        Step.DOMAIN_PAID,
        t7.deps.budget,
        provider="fake-search",
        operation="search",
        hold=asyncio.Event(),
        medidor=t7.medidor,
    )
    t7.handlers[Step.DOMAIN_PAID] = handler
    t7.extra["em_execucao"] = lambda: handler.paid_calls == 1


@given("a etapa não termina dentro do prazo de desligamento")
def _dado_cobranca_nao_termina(t7: T7State) -> None:
    handler = t7.handlers[Step.DOMAIN_PAID]
    assert isinstance(handler, ChargingHandler)
    assert handler.hold is not None
    assert not handler.hold.is_set()


# ---------------------------------------------------------------------------------------------
# Dado — R24 (logs)


@given(
    parsers.re(
        r'um job gratuito RUNNING com uma empresa cuja razão social contém "(?P<texto>[^"]*)"'
    )
)
def _dado_razao_social_com_contato(
    texto: str,
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Callable[..., Any],
    log_lines: list[str],  # a captura de log precisa começar antes do `Quando`
) -> None:
    empresas = _lote(t7, ctx, fabrica, cnpj_factory, run, 1)
    cid = empresas[0][0]
    t7.empresas["empresa"] = cid

    async def _grava_razao() -> None:
        async with fabrica() as s:
            await s.execute(update(CompanyRow).where(CompanyRow.id == cid).values(legal_name=texto))
            await s.commit()

    run(_grava_razao())
    _cria_job(t7, ctx, fabrica, run)


# ---------------------------------------------------------------------------------------------
# Quando


@when("um novo worker inicia depois que a posse expira")
def _quando_novo_worker_apos_posse(t7: T7State, run: Callable[..., Any]) -> None:
    t7.deps.clock.advance(POSSE_EXPIRADA)
    novo_worker(run, t7)


@when("um novo worker inicia depois que a posse dos 3 itens expira")
def _quando_novo_worker_apos_posse_3(t7: T7State, run: Callable[..., Any]) -> None:
    t7.deps.clock.advance(POSSE_EXPIRADA)
    novo_worker(run, t7)


@when("um novo worker inicia e executa um ciclo")
def _quando_novo_worker_e_ciclo(t7: T7State, run: Callable[..., Any]) -> None:
    novo_worker(run, t7)
    ciclo(run, t7)


@when("o novo worker processa o job até o fim")
def _quando_novo_worker_processa(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    ate_o_fim(run, t7, ctx.job_id)


@when("o worker recebe o sinal de término")
def _quando_sinal_de_termino(t7: T7State, run: Callable[..., Any]) -> None:
    worker = _em_execucao(t7, run)
    worker.request_shutdown()
    t7.extra["reservou_apos_sinal"] = run(worker.run_cycle())
    handler = _bloqueio(t7)

    async def _desliga() -> None:
        tarefa = asyncio.create_task(worker.shutdown())
        handler.release.set()  # as etapas terminam quando soltas; nenhum relógio avança
        await tarefa

    run(_desliga())
    t7.extra["saida"] = 0  # shutdown() voltou sem exceção


@when(parsers.re(r"o worker recebe o sinal de término e o prazo(?: de 30 segundos)? se esgota"))
def _quando_sinal_e_prazo_esgotado(t7: T7State, run: Callable[..., Any]) -> None:
    t7.worker_kwargs["shutdown_grace_seconds"] = PRAZO_INJETADO  # injeção, convenção 11
    worker = _em_execucao(t7, run)
    worker.request_shutdown()
    run(worker.shutdown())
    t7.extra["saida"] = 0


@when("o worker recebe o sinal de término duas vezes")
def _quando_dois_sinais(t7: T7State, run: Callable[..., Any]) -> None:
    worker = _em_execucao(t7, run)
    worker.request_shutdown()
    worker.request_shutdown(immediate=True)
    inicio = time.perf_counter()
    run(worker.shutdown())
    t7.extra["decorrido"] = time.perf_counter() - inicio


# ---------------------------------------------------------------------------------------------
# Então — R23


def _confere_um_item_por_etapa(
    t7: T7State, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any]
) -> None:
    empresas = {cid for cid, _ in t7.extra["lote"]}
    contagem = Counter((i.company_id, i.step) for i in _itens(fabrica, run, ctx.job_id))
    assert {cid for cid, _ in contagem} == empresas
    assert all(n == 1 for n in contagem.values()), dict(contagem)


@then("cada empresa tem exatamente um item por etapa")
def _entao_cada_empresa_um_item(
    t7: T7State, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any]
) -> None:
    _confere_um_item_por_etapa(t7, ctx, fabrica, run)


@then("a empresa tem exatamente um item por etapa")
def _entao_a_empresa_um_item(
    t7: T7State, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any]
) -> None:
    _confere_um_item_por_etapa(t7, ctx, fabrica, run)


@then("os 3 itens interrompidos ficam DONE com 2 tentativas contadas")
def _entao_interrompidos_done(
    t7: T7State, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any]
) -> None:
    por_id = {i.id: i for i in _itens(fabrica, run, ctx.job_id)}
    for item_id in t7.extra["interrompidos"]:
        item = por_id[item_id]
        assert item.status == JobItemStatus.DONE
        assert item.attempt_count == 2


@then("nenhum item concluído antes da queda foi executado de novo")
def _entao_nao_reexecutou(t7: T7State) -> None:
    for item_id in t7.extra["concluidos"]:
        vezes = sum(1 for h in t7.handlers.values() for c in h.calls if c.job_item_id == item_id)
        assert vezes == 1, f"item {item_id} executado {vezes} vezes"


@then("os 5 itens PENDING são processados")
def _entao_cinco_processados(
    t7: T7State, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any]
) -> None:
    for cid in t7.extra["pendentes"]:
        item = run(_banco.item(fabrica, ctx.job_id, cid, Step.REGISTRY))
        assert item is not None
        assert item.status == JobItemStatus.DONE


@then("o item em posse do outro worker não é tocado")
def _entao_posse_alheia_intacta(
    t7: T7State, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any]
) -> None:
    status, locked_until, attempts = t7.antes["alheio"]
    atual = run(_banco.item(fabrica, ctx.job_id, t7.extra["alheia"], Step.REGISTRY))
    assert atual.status == status == JobItemStatus.RUNNING
    assert atual.locked_until == locked_until
    assert atual.attempt_count == attempts


# ---------------------------------------------------------------------------------------------
# Então — R22 (desligamento)


@then(parsers.re(r"as (?P<n>\d+) etapas em execução terminam e seus itens ficam DONE"))
def _entao_etapas_terminam(
    n: str, t7: T7State, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any]
) -> None:
    ids = [c.job_item_id for c in _bloqueio(t7).calls]
    assert len(ids) == int(n) == t7.extra["n_em_execucao"]
    por_id = {i.id: i for i in _itens(fabrica, run, ctx.job_id)}
    for item_id in ids:
        assert por_id[item_id].status == JobItemStatus.DONE


@then("o worker não reserva novos itens")
def _entao_nao_reserva(t7: T7State) -> None:
    assert t7.extra["reservou_apos_sinal"] == 0
    assert len(_bloqueio(t7).calls) == t7.extra["n_em_execucao"]


@then("o worker encerra com código de saída 0")
def _entao_codigo_zero(t7: T7State) -> None:
    assert t7.extra["saida"] == 0


@then("a etapa é cancelada")
def _entao_etapa_cancelada(t7: T7State) -> None:
    assert _bloqueio(t7).cancelled == 1


@then(
    parsers.re(r"o item volta a (?P<status>[A-Z_]+), sem tentativa descontada e sem prazo de posse")
)
def _entao_item_volta(
    status: str, t7: T7State, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any]
) -> None:
    _confere_devolvido(_item_do_passo(fabrica, run, ctx.job_id, Step.REGISTRY), status)


@then(
    parsers.re(
        r"o item (?P<etapa>[A-Z_]+) volta a (?P<status>[A-Z_]+), "
        r"sem tentativa descontada e sem prazo de posse"
    )
)
def _entao_item_etapa_volta(
    etapa: str, status: str, t7: T7State, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any]
) -> None:
    _confere_devolvido(_item_do_passo(fabrica, run, ctx.job_id, Step[etapa]), status)


@then(
    parsers.re(
        r"o uso do provedor fica liquidado com (?P<unidades>\d+) unidades "
        r'e custo real "(?P<custo>[^"]*)"'
    )
)
def _entao_uso_liquidado(
    unidades: str, custo: str, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any]
) -> None:
    usos = run(_banco.usos(fabrica, ctx.job_id))
    assert len(usos) == 1
    assert usos[0].units == int(unidades)
    assert usos[0].actual_cost_usd == Decimal(custo)


@then("o worker encerra sem esperar o prazo")
def _entao_sem_esperar_prazo(t7: T7State) -> None:
    assert t7.extra["decorrido"] < 1.0


@then("o item interrompido volta à fila quando a posse expira")
def _entao_volta_a_fila(
    t7: T7State, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any]
) -> None:
    t7.deps.clock.advance(POSSE_EXPIRADA)
    reservados = _reserva(t7, fabrica, run, ctx.job_id, 1)
    assert len(reservados) == 1
    assert reservados[0].company_id == t7.empresas["empresa"]


# ---------------------------------------------------------------------------------------------
# Então — R24 (logs)


@then(
    parsers.re(
        r"cada linha de log é um JSON com \"event\", \"job_id\" e, quando houver, "
        r"\"job_item_id\", \"step\" e \"error_code\""
    )
)
def _entao_log_json(log_lines: list[str]) -> None:
    assert log_lines
    for linha in log_lines:
        registro = json.loads(linha)
        evento = registro["event"]
        if evento.startswith("worker.item."):
            for chave in ("job_id", "job_item_id", "step"):
                assert chave in registro, f"{evento} sem {chave}"
        elif evento.startswith("worker.job."):
            assert "job_id" in registro, f"{evento} sem job_id"
