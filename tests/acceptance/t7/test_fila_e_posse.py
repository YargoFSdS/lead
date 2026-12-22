"""Steps de `fila_e_posse.feature` (spec 07, §7.1; regras R4, R5, R6 e R9).

Steps comuns (lote, job, `ciclo`, reservas simples, estados do item) ficam em `conftest.py`;
aqui só o que é específico destes cenários. Os de posse (`tarefa "A"` e `"B"`) usam
`ClaimedItem` guardado em `t7.extra["tarefas"]`.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import timedelta
from typing import Any
from uuid import UUID

from pytest_bdd import given, parsers, scenarios, then, when
from sqlalchemy import select, text, update

from app.domain.enums import JobItemStatus, Step
from app.repositories import job_items
from app.repositories.models import JobItemRow
from app.repositories.types import ClaimedItem
from tests.acceptance.conftest import ScenarioState
from tests.acceptance.t7 import _banco
from tests.acceptance.t7._worker import T7State, ciclo, novo_worker
from tests.fixtures.t7 import lotes
from tests.fixtures.t7.handlers import BlockingHandler

scenarios("t7/fila_e_posse.feature")

_MAX_VOLTAS = 50
_TETO_DE_CONCORRENCIA = 3
_CODIGO_TEMPO = "WORKER_STEP_TIMEOUT"


# ---------------------------------------------------------------------------------------------
# ajudantes


def _primeira_empresa(t7: T7State) -> UUID:
    empresa: UUID = t7.extra["lote"][0][0]
    return empresa


def _itens(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> list[JobItemRow]:
    return run(_banco.itens(t7.deps.session_factory, ctx.job_id))  # type: ignore[no-any-return]


def _item_da_empresa(
    t7: T7State, ctx: ScenarioState, run: Callable[..., Any], company_id: UUID
) -> JobItemRow:
    achados = [
        i for i in _itens(t7, ctx, run) if i.company_id == company_id and i.step == Step.REGISTRY
    ]
    assert len(achados) == 1, f"esperava 1 item REGISTRY da empresa, achei {len(achados)}"
    return achados[0]


def _item_por_id(
    t7: T7State, ctx: ScenarioState, run: Callable[..., Any], item_id: UUID
) -> JobItemRow:
    for i in _itens(t7, ctx, run):
        if i.id == item_id:
            return i
    raise AssertionError("o item não existe no job")


async def _reserva_com_teto(
    t7: T7State, ctx: ScenarioState, fabrica: Any, limite: int
) -> list[ClaimedItem]:
    """Reserva numa sessão própria; `lock_timeout` curto garante que a reserva não espera."""
    async with fabrica() as s:
        await s.execute(text("SET LOCAL lock_timeout = '500ms'"))
        itens = await job_items.claim_items(
            s, now=t7.deps.clock.now(), limit=limite, job_id=ctx.job_id
        )
        await s.commit()
    return list(itens)


def _poe_item_reservado(
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    run: Callable[..., Any],
    *,
    segundos_da_posse: int,
    tentativas: int,
) -> None:
    """Marca o REGISTRY da primeira empresa como RUNNING, com posse e tentativas dadas."""
    empresa = _primeira_empresa(t7)
    now = t7.deps.clock.now()

    async def _go() -> None:
        async with fabrica() as s:
            await lotes.poe_itens(
                s,
                ctx.job_id,
                [empresa],
                Step.REGISTRY,
                status=JobItemStatus.RUNNING,
                attempt_count=tentativas,
                locked_until=now + timedelta(seconds=segundos_da_posse),
                now=now,
            )
            await s.commit()

    run(_go())
    t7.item = _item_da_empresa(t7, ctx, run, empresa).id
    t7.empresas["empresa"] = empresa


# ---------------------------------------------------------------------------------------------
# R4: reserva exclusiva


@when("2 tarefas reservam 10 itens cada uma ao mesmo tempo")
def _quando_duas_tarefas_reservam(
    t7: T7State, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any]
) -> None:
    async def _go() -> tuple[list[ClaimedItem], list[ClaimedItem]]:
        return await asyncio.gather(
            _reserva_com_teto(t7, ctx, fabrica, 10),
            _reserva_com_teto(t7, ctx, fabrica, 10),
        )

    a, b = run(_go())
    t7.extra["tarefas"] = {"A": a, "B": b}


@then(parsers.re(r"(?P<n>\d+) itens distintos ficam (?P<status>[A-Z_]+)"))
def _entao_n_itens_distintos(
    n: str, status: str, t7: T7State, ctx: ScenarioState, run: Callable[..., Any]
) -> None:
    alvo = [i for i in _itens(t7, ctx, run) if i.status == JobItemStatus[status]]
    assert len(alvo) == int(n)
    assert len({i.id for i in alvo}) == int(n)


@then("nenhum item foi entregue a mais de uma tarefa")
def _entao_sem_entrega_dupla(t7: T7State) -> None:
    a = {i.id for i in t7.extra["tarefas"]["A"]}
    b = {i.id for i in t7.extra["tarefas"]["B"]}
    assert len(a) == 10
    assert len(b) == 10
    assert not a & b


@then("cada item reservado tem prazo de posse no futuro e 1 tentativa contada")
def _entao_posse_futura(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    agora = t7.deps.clock.now()
    reservados = [i for i in _itens(t7, ctx, run) if i.status == JobItemStatus.RUNNING]
    assert reservados
    for item in reservados:
        assert item.locked_until is not None
        assert item.locked_until > agora
        assert item.attempt_count == 1


@given("que outra transação mantém travados 5 itens PENDING")
def _dado_outra_transacao_trava(
    t7: T7State, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any]
) -> None:
    """Sessão aberta com `FOR UPDATE` sobre 5 itens; fica aberta até a limpeza do cenário."""

    async def _go() -> Any:
        sessao = fabrica()  # @lento: sessão real, sem context manager, mantida aberta
        result = await sessao.execute(
            select(JobItemRow.id)
            .where(
                JobItemRow.job_id == ctx.job_id,
                JobItemRow.status == JobItemStatus.PENDING,
            )
            .order_by(JobItemRow.seq)
            .limit(5)
            .with_for_update()
        )
        assert len(result.all()) == 5
        return sessao

    t7.extra["travas"] = run(_go())


@when("uma tarefa reserva 20 itens")
def _quando_reserva_20_com_teto(
    t7: T7State, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any]
) -> None:
    t7.claimed = run(_reserva_com_teto(t7, ctx, fabrica, 20))


@then("a reserva devolve 15 itens sem esperar")
def _entao_reserva_15_sem_esperar(t7: T7State) -> None:
    assert len(t7.claimed) == 15


# ---------------------------------------------------------------------------------------------
# R5: posse vencida, volta à fila, tentativas e tarefas que perderam a posse


@given("um item RUNNING com prazo de posse vencido há 1 segundo e 1 tentativa contada")
def _dado_posse_vencida_1s(
    t7: T7State, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any]
) -> None:
    _poe_item_reservado(t7, ctx, fabrica, run, segundos_da_posse=-1, tentativas=1)


@then("esse item é entregue de novo, com 2 tentativas contadas e novo prazo de posse")
def _entao_entregue_de_novo(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    assert t7.item in {c.id for c in t7.claimed}
    item = _item_por_id(t7, ctx, run, t7.item)
    assert item.attempt_count == 2
    assert item.locked_until is not None
    assert item.locked_until > t7.deps.clock.now()


@given("um item RUNNING com prazo de posse daqui a 60 segundos")
def _dado_posse_valida_60s(
    t7: T7State, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any]
) -> None:
    _poe_item_reservado(t7, ctx, fabrica, run, segundos_da_posse=60, tentativas=1)


@given("nenhum outro item pendente no job")
def _dado_sem_outro_pendente(
    t7: T7State, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any]
) -> None:
    """Os demais itens do lote viram `DONE`, para o cenário ficar só com o item reservado."""

    async def _go() -> None:
        async with fabrica() as s:
            await s.execute(
                update(JobItemRow)
                .where(
                    JobItemRow.job_id == ctx.job_id,
                    JobItemRow.status == JobItemStatus.PENDING,
                )
                .values(status=JobItemStatus.DONE)
            )
            await s.commit()

    run(_go())


@given('um item reservado pela tarefa "A" cuja posse expirou')
def _dado_reservado_por_a(
    t7: T7State, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any]
) -> None:
    t7.extra.setdefault("tarefas", {})["A"] = run(_reserva_com_teto(t7, ctx, fabrica, 1))
    t7.deps.clock.advance(421)


@given('o mesmo item reservado de novo pela tarefa "B"')
def _dado_reservado_de_novo_por_b(
    t7: T7State, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any]
) -> None:
    anterior = t7.extra["tarefas"]["A"][0]
    itens_b = run(_reserva_com_teto(t7, ctx, fabrica, 50))
    assert anterior.id in {i.id for i in itens_b}
    t7.extra["tarefas"]["B"] = itens_b


@when('a tarefa "A" tenta concluir o item como DONE')
def _quando_a_conclui(
    t7: T7State, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any]
) -> None:
    item_a = t7.extra["tarefas"]["A"][0]

    async def _go() -> bool:
        async with fabrica() as s:
            ok = await job_items.complete_item(
                s,
                item_a,
                status=JobItemStatus.DONE,
                now=t7.deps.clock.now(),
                next_step=Step.DOMAIN_FREE,
                counters={"registry.active": 1},
            )
            await s.commit()
        return ok

    t7.extra["conclusao_a"] = run(_go())


@then('a conclusão da tarefa "A" é recusada')
def _entao_conclusao_recusada(t7: T7State) -> None:
    assert t7.extra["conclusao_a"] is False


@then('o item continua RUNNING em posse da tarefa "B"')
def _entao_continua_com_b(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    alvo = t7.extra["tarefas"]["A"][0].id
    posse_b = next(c for c in t7.extra["tarefas"]["B"] if c.id == alvo)
    item = _item_por_id(t7, ctx, run, alvo)
    assert item.status == JobItemStatus.RUNNING
    assert item.locked_until == posse_b.locked_until


@then('nenhuma etapa seguinte foi criada pela tarefa "A"')
def _entao_sem_etapa_seguinte_de_a(
    t7: T7State, ctx: ScenarioState, run: Callable[..., Any]
) -> None:
    empresa = t7.extra["tarefas"]["A"][0].company_id
    criadas = [
        i for i in _itens(t7, ctx, run) if i.company_id == empresa and i.step == Step.DOMAIN_FREE
    ]
    assert criadas == []


@then('os contadores devolvidos pela etapa da tarefa "A" não foram somados ao job')
def _entao_contadores_de_a_nao_somados(
    t7: T7State, ctx: ScenarioState, run: Callable[..., Any]
) -> None:
    job = run(_banco.job(t7.deps.session_factory, ctx.job_id))
    assert job.counters.get("registry.active", 0) == 0


@given("um item RUNNING com prazo de posse vencido e 3 tentativas contadas")
def _dado_posse_vencida_3_tentativas(
    t7: T7State, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any]
) -> None:
    _poe_item_reservado(t7, ctx, fabrica, run, segundos_da_posse=-1, tentativas=3)


@then("o item não é entregue a nenhuma tarefa")
def _entao_nao_entregue(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    empresa = t7.empresas["empresa"]
    assert t7.handlers[Step.REGISTRY].executions(empresa) == 0
    assert _item_por_id(t7, ctx, run, t7.item).attempt_count == 3


# ---------------------------------------------------------------------------------------------
# R5 e R9: tempo máximo da etapa


@given("que a etapa REGISTRY demora mais que STEP_TIMEOUT_SECONDS para uma empresa")
def _dado_etapa_demora(t7: T7State) -> None:
    empresa = _primeira_empresa(t7)
    t7.empresas["empresa"] = empresa
    t7.worker_kwargs["step_timeout_seconds"] = 0.01
    t7.handlers[Step.REGISTRY] = BlockingHandler(Step.REGISTRY, only={empresa}, medidor=t7.medidor)


@when("o worker processa o item dessa empresa")
def _quando_processa_item_dessa_empresa(t7: T7State, run: Callable[..., Any]) -> None:
    ciclo(run, t7)


@then(
    parsers.re(
        r'o item volta a (?P<status>[A-Z_]+) com o código "(?P<codigo>[^"]*)" '
        r"e nova tentativa agendada"
    )
)
def _entao_volta_com_codigo(
    status: str, codigo: str, t7: T7State, ctx: ScenarioState, run: Callable[..., Any]
) -> None:
    item = _item_da_empresa(t7, ctx, run, t7.empresas["empresa"])
    assert item.status == JobItemStatus[status]
    assert item.error_code == codigo
    assert item.next_retry_at is not None
    assert item.next_retry_at > t7.deps.clock.now()


# ---------------------------------------------------------------------------------------------
# R6: concorrência por empresa e MAX_COMPANY_CONCURRENCY


@given("que cada etapa REGISTRY fica em execução até ser liberada")
def _dado_etapa_presa(t7: T7State) -> None:
    t7.handlers[Step.REGISTRY] = BlockingHandler(Step.REGISTRY, medidor=t7.medidor)


async def _espera_so_presas(worker: Any, handler: BlockingHandler, base: int) -> None:
    """Espera (com tempo real, há E/S) até só restarem tarefas presas no handler."""
    for _ in range(1_000):
        if len(worker._tasks) == handler.started - base:
            return
        await asyncio.sleep(0.005)
    raise AssertionError("as tarefas de outras etapas não terminaram")


@when("o worker processa o job")
def _quando_processa_job_bloqueado(
    t7: T7State, ctx: ScenarioState, run: Callable[..., Any]
) -> None:
    """Uma volta por ciclo: espera as tarefas presas, anota RUNNING, solta e drena."""
    handler = t7.handlers[Step.REGISTRY]
    assert isinstance(handler, BlockingHandler)
    worker = t7.worker if t7.worker is not None else novo_worker(run, t7)
    anotados: list[int] = []
    for _ in range(_MAX_VOLTAS):
        base = handler.started
        disparados = int(run(worker.run_cycle()))
        if disparados == 0:
            run(worker.drain())
            t7.extra["running"] = anotados
            return
        # itens de outras etapas (handlers rápidos) terminam sozinhos: sobram só os presos
        run(_espera_so_presas(worker, handler, base))
        contagem = run(_banco.contagem_por_status(t7.deps.session_factory, ctx.job_id))
        anotados.append(contagem.get(JobItemStatus.RUNNING, 0))
        handler.release.set()
        run(worker.drain())
        handler.release = asyncio.Event()
    raise AssertionError(f"o job não terminou em {_MAX_VOLTAS} voltas")


@then(parsers.parse("no máximo {n:d} etapas estiveram em execução ao mesmo tempo"))
def _entao_no_maximo_etapas(n: int, t7: T7State) -> None:
    assert t7.medidor.max_total <= n


@then(parsers.parse("o worker nunca manteve mais de {n:d} itens RUNNING em seu nome"))
def _entao_nunca_mais_de_running(n: int, t7: T7State) -> None:
    anotados = t7.extra["running"]
    assert anotados, "nenhuma contagem foi anotada"
    assert max(anotados) <= n


@then("em nenhum momento houve dois itens RUNNING da mesma empresa")
def _entao_uma_etapa_por_empresa(t7: T7State) -> None:
    assert t7.medidor.max_por_empresa == 1
