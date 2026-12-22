"""Steps de `estados_do_job.feature` (spec 07, R1, R2, R12, R15, R16, R21)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest
from pytest_bdd import given, parsers, scenarios, then, when
from sqlalchemy import update

from app.core.errors import ProviderTemporaryError
from app.domain.constants import SEED_PAGE_SIZE
from app.domain.counters import validate_counters
from app.domain.enums import JobItemStatus, JobStatus, Step, StepOutcome
from app.domain.models import JobOptions, StepResult
from app.domain.pipeline import DEFAULT_NEXT
from app.repositories import companies, jobs
from app.repositories.models import JobRow
from app.worker.job_state import allowed_sources, can_transition, cancel_job
from tests.acceptance.conftest import ScenarioState
from tests.acceptance.t7 import _banco
from tests.acceptance.t7._worker import T7State, ciclo, espera, novo_worker
from tests.fixtures.cnpj import CnpjFactory
from tests.fixtures.t7 import lotes
from tests.fixtures.t7.handlers import BlockingHandler, ChargingHandler

scenarios("t7/estados_do_job.feature")

ETAPA = r"(?P<etapa>[A-Z_]+)"
STATUS = r"(?P<status>[A-Z_]+)"
NOME = r'"(?P<nome>[^"]+)"'


# ---------------------------------------------------------------------------------------------
# ajudantes


def _trabalhador(run: Callable[..., Any], t7: T7State) -> Any:
    return t7.worker if t7.worker is not None else novo_worker(run, t7)


def _cria_lote(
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

    import_id, empresas = run(_go())
    ctx.import_id = import_id
    t7.extra["lote"] = empresas
    return empresas


def _cria_job_com_itens(
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    run: Callable[..., Any],
    empresas: list[tuple[UUID, str]],
    *,
    status: JobStatus,
    seeded: bool = False,
    mix: tuple[tuple[JobItemStatus, int], ...] = (),
    step: Step = Step.REGISTRY,
    options: JobOptions | None = None,
    budget: str = "10",
    posse: timedelta | None = None,
    tentativas: int = 0,
) -> UUID:
    """Cria o job e, para cada `(estado, quantos)` de `mix`, os itens das próximas empresas."""

    async def _go() -> UUID:
        now = t7.deps.clock.now()
        async with fabrica() as s:
            job_id = await lotes.cria_job(
                s,
                ctx.import_id,
                status=status,
                seeded=seeded,
                budget=budget,
                options=options,
                now=now,
            )
            inicio = 0
            for estado, quantos in mix:
                ids = [cid for cid, _ in empresas[inicio : inicio + quantos]]
                await lotes.poe_itens(
                    s,
                    job_id,
                    ids,
                    step,
                    status=estado,
                    attempt_count=tentativas,
                    locked_until=None if posse is None else now + posse,
                    now=now,
                )
                inicio += quantos
            await s.commit()
        return job_id

    job_id = run(_go())
    ctx.job_id = job_id
    return job_id


def _cria_job_nomeado(
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Callable[..., Any],
    nome: str,
    *,
    n: int,
    **kwargs: Any,
) -> UUID:
    """Job com lote próprio (`n` empresas), guardado em `t7.jobs[nome]`; o relógio avança 1 s."""
    t7.deps.clock.advance(timedelta(seconds=1))  # type: ignore[attr-defined]
    empresas = _cria_lote(t7, ctx, fabrica, cnpj_factory, run, n)
    job_id = _cria_job_com_itens(t7, ctx, fabrica, run, empresas, **kwargs)
    t7.jobs[nome] = job_id
    t7.extra[f"import:{nome}"] = ctx.import_id
    return job_id


def _job_nomeado(t7: T7State, run: Callable[..., Any], nome: str) -> JobRow:
    return run(_banco.job(t7.deps.session_factory, t7.jobs[nome]))  # type: ignore[no-any-return]


def _job_do_cenario(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> JobRow:
    return run(_banco.job(t7.deps.session_factory, ctx.job_id))  # type: ignore[no-any-return]


def _itens_do_cenario(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> list[Any]:
    return run(_banco.itens(t7.deps.session_factory, ctx.job_id))  # type: ignore[no-any-return]


def _registry(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> list[Any]:
    return [i for i in _itens_do_cenario(t7, ctx, run) if i.step == Step.REGISTRY]


def _libera_bloqueios(t7: T7State) -> None:
    for handler in t7.handlers.values():
        if isinstance(handler, BlockingHandler):
            handler.release.set()
        if isinstance(handler, ChargingHandler) and handler.hold is not None:
            handler.hold.set()


def _cancela_e_libera(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    """Cancela o job, libera as etapas em execução, drena e roda mais um ciclo."""
    t7.antes["itens"] = {(i.company_id, i.step) for i in _itens_do_cenario(t7, ctx, run)}
    run(cancel_job(t7.deps, ctx.job_id))
    _libera_bloqueios(t7)
    run(_trabalhador(run, t7).drain())
    ciclo(run, t7)


# ---------------------------------------------------------------------------------------------
# R1: máquina de estados (esquema sem banco; concorrência com commit real)


@given(parsers.re(rf"um job no estado {STATUS}"))
def _dado_job_no_estado(status: str, ctx: ScenarioState) -> None:
    ctx.extra["de"] = JobStatus[status]


@when(parsers.re(rf"é pedida a transição para {STATUS}"))
def _quando_transicao(status: str, ctx: ScenarioState) -> None:
    ctx.extra["aceita"] = can_transition(ctx.extra["de"], JobStatus[status])


@then(parsers.re(r"a transição é (?P<resultado>aceita|recusada)"))
def _entao_transicao(resultado: str, ctx: ScenarioState) -> None:
    assert ctx.extra["aceita"] is (resultado == "aceita")


@given("um job RUNNING")
def _dado_job_running(
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Callable[..., Any],
) -> None:
    empresas = _cria_lote(t7, ctx, fabrica, cnpj_factory, run, 0)
    _cria_job_com_itens(t7, ctx, fabrica, run, empresas, status=JobStatus.RUNNING)


@when("são pedidas ao mesmo tempo as transições para COMPLETED e para CANCELLED")
def _quando_concorrentes(
    t7: T7State, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any]
) -> None:
    async def _tenta(para: JobStatus) -> bool:
        async with fabrica() as s:
            ok = await jobs.set_job_status(
                s, ctx.job_id, para, now=t7.deps.clock.now(), expected=allowed_sources(para)
            )
            await s.commit()
        return ok

    async def _go() -> tuple[bool, bool]:
        a, b = await asyncio.gather(_tenta(JobStatus.COMPLETED), _tenta(JobStatus.CANCELLED))
        return a, b

    ctx.extra["vencedoras"] = run(_go())


@then("exatamente uma transição é aceita")
def _entao_uma_aceita(ctx: ScenarioState) -> None:
    assert sum(ctx.extra["vencedoras"]) == 1


@then("o estado final do job é o da transição aceita")
def _entao_estado_final(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    completou, _ = ctx.extra["vencedoras"]
    esperado = JobStatus.COMPLETED if completou else JobStatus.CANCELLED
    assert _job_do_cenario(t7, ctx, run).status == esperado


# ---------------------------------------------------------------------------------------------
# R2: admissão


@given(parsers.re(r"os jobs QUEUED (?P<nomes>.+), criados nessa ordem"))
def _dado_jobs_queued_em_ordem(
    nomes: str,
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Callable[..., Any],
) -> None:
    for nome in _nomes(nomes):
        _cria_job_nomeado(t7, ctx, fabrica, cnpj_factory, run, nome, n=0, status=JobStatus.QUEUED)


@given(parsers.re(rf"o job {NOME} RUNNING com todos os itens concluídos"))
def _dado_job_concluido(
    nome: str,
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Callable[..., Any],
) -> None:
    _cria_job_nomeado(
        t7,
        ctx,
        fabrica,
        cnpj_factory,
        run,
        nome,
        n=3,
        status=JobStatus.RUNNING,
        seeded=True,
        mix=((JobItemStatus.DONE, 3),),
    )


@given(parsers.re(rf"o job {NOME} QUEUED"))
def _dado_job_nomeado_queued(
    nome: str,
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Callable[..., Any],
) -> None:
    _cria_job_nomeado(t7, ctx, fabrica, cnpj_factory, run, nome, n=0, status=JobStatus.QUEUED)


@given(
    parsers.re(
        r"os jobs gratuitos RUNNING (?P<nomes>.+), "
        r"cada um com (?P<n>\d+) empresas ativas ainda não semeadas"
    )
)
def _dado_jobs_nao_semeados(
    nomes: str,
    n: str,
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Callable[..., Any],
) -> None:
    for nome in _nomes(nomes):
        _cria_job_nomeado(
            t7, ctx, fabrica, cnpj_factory, run, nome, n=int(n), status=JobStatus.RUNNING
        )


@then(
    parsers.re(
        rf'"(?P<primeiro>[^"]+)" e "(?P<segundo>[^"]+)" '
        rf"ficam {STATUS} com data de início preenchida"
    )
)
def _entao_dois_com_inicio(
    primeiro: str, segundo: str, status: str, t7: T7State, run: Callable[..., Any]
) -> None:
    for nome in (primeiro, segundo):
        job = _job_nomeado(t7, run, nome)
        assert job.status == JobStatus[status]
        assert job.started_at is not None


@then(parsers.re(rf"{NOME} fica {STATUS} com data de início preenchida"))
def _entao_inicio_preenchido(nome: str, status: str, t7: T7State, run: Callable[..., Any]) -> None:
    job = _job_nomeado(t7, run, nome)
    assert job.status == JobStatus[status]
    assert job.started_at is not None


@then(parsers.re(rf"{NOME} fica {STATUS} com data de término preenchida"))
def _entao_nomeado_termino(nome: str, status: str, t7: T7State, run: Callable[..., Any]) -> None:
    job = _job_nomeado(t7, run, nome)
    assert job.status == JobStatus[status]
    assert job.finished_at is not None


@then(parsers.re(rf"{NOME} fica {STATUS}"))
def _entao_nomeado_fica(nome: str, status: str, t7: T7State, run: Callable[..., Any]) -> None:
    assert _job_nomeado(t7, run, nome).status == JobStatus[status]


@then(parsers.re(rf"{NOME} continua {STATUS}"))
def _entao_nomeado_continua(nome: str, status: str, t7: T7State, run: Callable[..., Any]) -> None:
    assert _job_nomeado(t7, run, nome).status == JobStatus[status]


def _nomes(texto: str) -> list[str]:
    return [parte.strip('"') for parte in texto.replace(" e ", ", ").split(", ") if parte]


# ---------------------------------------------------------------------------------------------
# R16: conclusão


@given(parsers.re(r"um job gratuito RUNNING, totalmente semeado, com itens apenas DONE e SKIPPED"))
def _dado_job_done_skipped(
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Callable[..., Any],
) -> None:
    empresas = _cria_lote(t7, ctx, fabrica, cnpj_factory, run, 2)
    _cria_job_com_itens(
        t7,
        ctx,
        fabrica,
        run,
        empresas,
        status=JobStatus.RUNNING,
        seeded=True,
        mix=((JobItemStatus.DONE, 1), (JobItemStatus.SKIPPED, 1)),
    )


@given(
    parsers.re(
        r"um job gratuito RUNNING, totalmente semeado, "
        r"com (?P<feitos>\d+) itens DONE e (?P<falhos>\d+) (?:item|itens) FAILED"
    )
)
def _dado_job_done_failed(
    feitos: str,
    falhos: str,
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Callable[..., Any],
) -> None:
    total = int(feitos) + int(falhos)
    empresas = _cria_lote(t7, ctx, fabrica, cnpj_factory, run, total)
    _cria_job_com_itens(
        t7,
        ctx,
        fabrica,
        run,
        empresas,
        status=JobStatus.RUNNING,
        seeded=True,
        mix=((JobItemStatus.DONE, int(feitos)), (JobItemStatus.FAILED, int(falhos))),
    )


@given(
    "um job gratuito RUNNING sobre o lote com a primeira página semeada "
    "e todos os seus itens concluídos"
)
def _dado_primeira_pagina(
    t7: T7State, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any]
) -> None:
    async def _go() -> tuple[UUID, set[UUID]]:
        now = t7.deps.clock.now()
        async with fabrica() as s:
            pagina = await companies.list_companies_for_seeding(
                s, ctx.import_id, after_cnpj=None, limit=SEED_PAGE_SIZE
            )
            job_id = await lotes.cria_job(
                s, ctx.import_id, status=JobStatus.RUNNING, seeded=False, now=now
            )
            ids = [p.company_id for p in pagina]
            await lotes.poe_itens(s, job_id, ids, Step.REGISTRY, status=JobItemStatus.DONE, now=now)
            await jobs.increment_counters(s, job_id, {"worker.companies_seeded": len(pagina)})
            await s.execute(
                update(JobRow).where(JobRow.id == job_id).values(seed_cursor=pagina[-1].cnpj)
            )
            await s.commit()
        return job_id, set(ids)

    ctx.job_id, t7.extra["primeira_pagina"] = run(_go())


@given("um lote importado sem nenhuma empresa aceita")
def _dado_lote_vazio(
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Callable[..., Any],
) -> None:
    _cria_lote(t7, ctx, fabrica, cnpj_factory, run, 0)


@given(parsers.re(r"um job gratuito QUEUED sobre um lote com (?P<n>\d+) empresas"))
def _dado_queued_sobre_lote(
    n: str,
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Callable[..., Any],
) -> None:
    empresas = _cria_lote(t7, ctx, fabrica, cnpj_factory, run, int(n))
    _cria_job_com_itens(t7, ctx, fabrica, run, empresas, status=JobStatus.QUEUED)


@then(parsers.re(rf"o job fica {STATUS}"))
def _entao_job_fica(status: str, t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    assert _job_do_cenario(t7, ctx, run).status == JobStatus[status]


@given(
    parsers.re(r'que a leitura de empresas para semear "(?P<nome>[^"]+)" falha de forma inesperada')
)
def _dado_leitura_falha(nome: str, t7: T7State, monkeypatch: pytest.MonkeyPatch) -> None:
    alvo = t7.extra[f"import:{nome}"]
    original = companies.list_companies_for_seeding

    async def _falha(session: Any, import_id: UUID, *args: Any, **kwargs: Any) -> Any:
        if import_id == alvo:
            raise RuntimeError("falha inesperada de teste")
        return await original(session, import_id, *args, **kwargs)

    monkeypatch.setattr(companies, "list_companies_for_seeding", _falha)


@then(parsers.re(rf"{NOME} não tem item PENDING"))
def _entao_sem_pending(nome: str, t7: T7State, run: Callable[..., Any]) -> None:
    contagem = run(_banco.contagem_por_status(t7.deps.session_factory, t7.jobs[nome]))
    assert contagem.get(JobItemStatus.PENDING, 0) == 0


@then("o job tem itens REGISTRY da segunda página")
def _entao_segunda_pagina(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    primeira = t7.extra["primeira_pagina"]
    assert any(i.company_id not in primeira for i in _registry(t7, ctx, run))


@given(
    parsers.re(r"um job PAUSED_BUDGET, totalmente semeado, com itens apenas DONE e WAITING_BUDGET")
)
def _dado_pausado(
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Callable[..., Any],
) -> None:
    empresas = _cria_lote(t7, ctx, fabrica, cnpj_factory, run, 2)
    _cria_job_com_itens(
        t7,
        ctx,
        fabrica,
        run,
        empresas,
        status=JobStatus.PAUSED_BUDGET,
        seeded=True,
        mix=((JobItemStatus.DONE, 1), (JobItemStatus.WAITING_BUDGET, 1)),
    )


# ---------------------------------------------------------------------------------------------
# R12: cancelamento


@given(parsers.re(r"(?P<n>\d+) etapas em execução que só terminam quando liberadas"))
def _dado_etapas_bloqueadas(n: str, t7: T7State, run: Callable[..., Any]) -> None:
    handler = BlockingHandler(Step.REGISTRY, medidor=t7.medidor)
    t7.handlers[Step.REGISTRY] = handler
    run(_trabalhador(run, t7).run_cycle())
    espera(run, lambda: handler.started == int(n))


@given(
    "1 etapa REGISTRY em execução que só termina quando liberada e então falha de forma temporária"
)
def _dado_etapa_falha_quando_liberada(t7: T7State, run: Callable[..., Any]) -> None:
    handler = BlockingHandler(Step.REGISTRY, medidor=t7.medidor)
    handler.script(ProviderTemporaryError())
    t7.handlers[Step.REGISTRY] = handler
    run(_trabalhador(run, t7).run_cycle())
    espera(run, lambda: handler.started == 1)


@given("um job RUNNING com busca habilitada e 1 etapa DOMAIN_PAID em execução com cobrança aberta")
def _dado_cobranca_aberta(
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Callable[..., Any],
) -> None:
    empresas = _cria_lote(t7, ctx, fabrica, cnpj_factory, run, 1)
    t7.empresas["empresa"] = empresas[0][0]
    _cria_job_com_itens(
        t7,
        ctx,
        fabrica,
        run,
        empresas,
        status=JobStatus.RUNNING,
        seeded=True,
        mix=((JobItemStatus.PENDING, 1),),
        step=Step.DOMAIN_PAID,
        options=JobOptions(search_enabled=True),
        budget="1.00",
    )
    hold = asyncio.Event()
    handler = ChargingHandler(
        Step.DOMAIN_PAID,
        t7.deps.budget,
        provider="fake-search",
        operation="search",
        hold=hold,
        medidor=t7.medidor,
    )
    t7.handlers[Step.DOMAIN_PAID] = handler
    run(_trabalhador(run, t7).run_cycle())
    espera(run, lambda: handler.paid_calls == 1)


@given(
    "um job gratuito CANCELLED com 1 item REGISTRY RUNNING "
    "com prazo de posse vencido há 1 segundo e 1 tentativa contada"
)
def _dado_item_morto(
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Callable[..., Any],
) -> None:
    empresas = _cria_lote(t7, ctx, fabrica, cnpj_factory, run, 1)
    t7.empresas["empresa"] = empresas[0][0]
    _cria_job_com_itens(
        t7,
        ctx,
        fabrica,
        run,
        empresas,
        status=JobStatus.CANCELLED,
        seeded=True,
        mix=((JobItemStatus.RUNNING, 1),),
        posse=timedelta(seconds=-1),
        tentativas=1,
    )


@given(
    parsers.re(
        r"que a etapa REGISTRY devolve o contador \"(?P<chave>[^\"]+)\" "
        r"igual a (?P<valor>\d+) para uma das empresas"
    )
)
def _dado_contador_da_etapa(chave: str, valor: str, t7: T7State) -> None:
    primeira = t7.extra["lote"][0][0]
    t7.handlers[Step.REGISTRY].script(
        StepResult(
            outcome=StepOutcome.DONE,
            next_step=DEFAULT_NEXT[Step.REGISTRY],
            counters={chave: int(valor)},
        ),
        company_id=primeira,
    )


@when("o job é cancelado e as etapas em execução são liberadas")
def _quando_cancela_etapas(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    _cancela_e_libera(t7, ctx, run)


@when("o job é cancelado e a etapa em execução é liberada")
def _quando_cancela_etapa(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    _cancela_e_libera(t7, ctx, run)


@then("os 2 itens que estavam em execução ficam DONE")
def _entao_em_execucao_done(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    empresas = {c.company_id for c in t7.handlers[Step.REGISTRY].calls}
    itens = [i for i in _registry(t7, ctx, run) if i.company_id in empresas]
    assert len(itens) == 2
    assert all(i.status == JobItemStatus.DONE for i in itens)


@then("os 8 itens que estavam PENDING ficam CANCELLED")
def _entao_pendentes_cancelados(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    empresas = {c.company_id for c in t7.handlers[Step.REGISTRY].calls}
    itens = [i for i in _registry(t7, ctx, run) if i.company_id not in empresas]
    assert len(itens) == 8
    assert all(i.status == JobItemStatus.CANCELLED for i in itens)


@then(parsers.re(r"nenhuma etapa seguinte foi criada para (?:essas 2 empresas|a empresa)"))
def _entao_sem_etapa_seguinte(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    atuais = {(i.company_id, i.step) for i in _itens_do_cenario(t7, ctx, run)}
    assert not (atuais - t7.antes.get("itens", set()))


@then("nenhuma etapa começou depois do cancelamento")
def _entao_nada_depois(t7: T7State) -> None:
    assert len(t7.handlers[Step.REGISTRY].calls) == 2


# ---------------------------------------------------------------------------------------------
# R21: contadores


@given("um job gratuito RUNNING")
def _dado_job_gratuito_running(
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Callable[..., Any],
) -> None:
    empresas = _cria_lote(t7, ctx, fabrica, cnpj_factory, run, 0)
    _cria_job_com_itens(t7, ctx, fabrica, run, empresas, status=JobStatus.RUNNING)


@when(
    parsers.re(
        r'(?P<n>\d+) tarefas incrementam o contador "(?P<chave>[^"]+)" do job ao mesmo tempo'
    )
)
def _quando_incrementam(
    n: str, chave: str, t7: T7State, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any]
) -> None:
    async def _um() -> None:
        async with fabrica() as s:
            await jobs.increment_counters(s, ctx.job_id, {chave: 1})
            await s.commit()

    async def _go() -> None:
        await asyncio.gather(*(_um() for _ in range(int(n))))

    run(_go())


@then(parsers.re(r'o contador "(?P<chave>[^"]+)" do job vale (?P<valor>\d+)'))
def _entao_contador_do_job(
    chave: str, valor: str, t7: T7State, ctx: ScenarioState, run: Callable[..., Any]
) -> None:
    assert _job_do_cenario(t7, ctx, run).counters.get(chave, 0) == int(valor)


@then(parsers.re(rf'o contador "(?P<chave>[^"]+)" de {NOME} vale (?P<valor>\d+)'))
def _entao_contador_de_nomeado(
    chave: str, nome: str, valor: str, t7: T7State, run: Callable[..., Any]
) -> None:
    assert _job_nomeado(t7, run, nome).counters.get(chave, 0) == int(valor)


@then(parsers.re(rf"o job tem (?P<n>\d+) itens {ETAPA} em (?P<status>[A-Z_]+)"))
def _entao_itens_em(
    n: str, etapa: str, status: str, t7: T7State, ctx: ScenarioState, run: Callable[..., Any]
) -> None:
    itens = [i for i in _itens_do_cenario(t7, ctx, run) if i.step == Step[etapa]]
    assert len([i for i in itens if i.status == JobItemStatus[status]]) == int(n)


@then("todas as chaves de contador do job pertencem ao catálogo da Fase 0")
def _entao_catalogo(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    validate_counters(_job_do_cenario(t7, ctx, run).counters)


# ---------------------------------------------------------------------------------------------
# Itens de job cancelado (R12, R5)
