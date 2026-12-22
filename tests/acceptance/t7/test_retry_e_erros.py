"""Cenários de `retry_e_erros.feature` (T7-07): novas tentativas, Retry-After e erros."""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from typing import Any

from pytest_bdd import given, parsers, scenarios, then

from app.core import errors as erros
from app.core.errors import PermanentError, ProviderRateLimitedError, ProviderTemporaryError
from app.domain.constants import RETRY_AFTER_MAX_SECONDS, RETRY_BASE_SECONDS, RETRY_MAX_SECONDS
from app.domain.enums import JobItemStatus, Step, StepOutcome
from app.domain.models import StepResult
from tests.acceptance.conftest import ScenarioState
from tests.acceptance.t7 import _banco
from tests.acceptance.t7._worker import T7State
from tests.fixtures.cnpj import CnpjFactory
from tests.fixtures.t7 import lotes

scenarios("t7/retry_e_erros.feature")

ETAPA_RE = r"(?P<etapa>[A-Z_]+)"


def _job(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> Any:
    return run(_banco.job(t7.deps.session_factory, ctx.job_id))


def _guarda_contadores(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    """Lê os contadores do job antes do `Quando` (a diferença é o que o `Quando` somou)."""
    t7.antes["contadores"] = dict(_job(t7, ctx, run).counters)


def _roteiro(t7: T7State, etapa: str, *outcomes: Any, company_id: Any = None) -> None:
    t7.handlers[Step[etapa]].script(*outcomes, company_id=company_id)


# ---------------------------------------------------------------------------------------------
# Dado: constantes, relógio e aleatoriedade


@given(
    parsers.re(r"RETRY_BASE_SECONDS igual a (?P<base>\d+) e RETRY_MAX_SECONDS igual a (?P<cap>\d+)")
)
def _dado_constantes_retry(base: str, cap: str) -> None:
    assert float(base) == RETRY_BASE_SECONDS
    assert float(cap) == RETRY_MAX_SECONDS


@given("o relógio e o gerador aleatório controlados pelo teste")
def _dado_relogio_controlado() -> None:
    # Já são controlados pela fixture `clock` e pelo `Worker` com `random.Random(0)`.
    return None


@given(parsers.re(rf"que a etapa {ETAPA_RE} falha de forma temporária na tentativa (?P<n>\d+)"))
def _dado_falha_temporaria_na_tentativa(
    etapa: str,
    n: str,
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    run: Callable[..., Any],
) -> None:
    empresa = t7.empresas["empresa"]
    _roteiro(t7, etapa, ProviderTemporaryError(""))
    _guarda_contadores(t7, ctx, run)

    async def _go() -> None:
        async with fabrica() as s:
            await lotes.poe_itens(
                s,
                ctx.job_id,
                [empresa],
                Step[etapa],
                attempt_count=int(n) - 1,
                now=t7.deps.clock.now(),
            )
            await s.commit()

    run(_go())


@given(
    parsers.re(
        rf"que a etapa {ETAPA_RE} falha de forma temporária pedindo Retry-After de "
        r"(?P<segundos>\d+) segundos"
    )
)
def _dado_falha_retry_after(
    etapa: str, segundos: str, t7: T7State, ctx: ScenarioState, run: Callable[..., Any]
) -> None:
    _roteiro(t7, etapa, ProviderRateLimitedError("", retry_after_seconds=float(segundos)))
    _guarda_contadores(t7, ctx, run)


@given(
    parsers.re(
        rf'que a etapa {ETAPA_RE} sempre falha de forma temporária com o código "(?P<codigo>[^"]*)"'
    )
)
def _dado_sempre_falha_temporaria(
    etapa: str, codigo: str, t7: T7State, ctx: ScenarioState, run: Callable[..., Any]
) -> None:
    _roteiro(t7, etapa, ProviderTemporaryError("", error_code=codigo))
    _guarda_contadores(t7, ctx, run)


@given(parsers.re(rf"que a etapa {ETAPA_RE} falha de forma temporária só na primeira tentativa"))
def _dado_falha_so_na_primeira(
    etapa: str, t7: T7State, ctx: ScenarioState, run: Callable[..., Any]
) -> None:
    _roteiro(
        t7,
        etapa,
        ProviderTemporaryError(""),
        StepResult(outcome=StepOutcome.DONE, next_step=Step.DOMAIN_FREE),
    )
    _guarda_contadores(t7, ctx, run)


@given(
    parsers.re(
        rf'que a etapa {ETAPA_RE} falha de forma definitiva com o código "(?P<codigo>[^"]*)"'
    )
)
def _dado_falha_definitiva(
    etapa: str, codigo: str, t7: T7State, ctx: ScenarioState, run: Callable[..., Any]
) -> None:
    _roteiro(t7, etapa, PermanentError("", error_code=codigo))
    _guarda_contadores(t7, ctx, run)


@given(
    parsers.re(
        rf"que a etapa {ETAPA_RE} lança uma exceção inesperada "
        r'cuja mensagem contém "(?P<texto>[^"]*)"'
    )
)
def _dado_excecao_inesperada(
    etapa: str,
    texto: str,
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Callable[..., Any],
) -> None:
    """Uma segunda empresa do job termina DONE: prova que o worker segue com os outros itens."""
    empresa = t7.empresas["empresa"]
    _roteiro(t7, etapa, RuntimeError(texto), company_id=empresa)
    _guarda_contadores(t7, ctx, run)

    async def _go() -> Any:
        async with fabrica() as s:
            outras = await lotes.cria_raiz(
                s,
                cnpj_factory,
                ctx.import_id,
                filiais=0,
                com_matriz=True,
                now=t7.deps.clock.now(),
            )
            await lotes.poe_itens(
                s,
                ctx.job_id,
                [cid for cid, _ in outras],
                Step[etapa],
                now=t7.deps.clock.now(),
            )
            await s.commit()
        return outras

    outras = run(_go())
    t7.extra["outra_empresa"] = outras[0][0]


@given(
    parsers.re(rf'que a etapa {ETAPA_RE} falha com (?P<classe>\w+) e o código "(?P<codigo>[^"]*)"')
)
def _dado_falha_com_classe(
    etapa: str,
    classe: str,
    codigo: str,
    t7: T7State,
    ctx: ScenarioState,
    run: Callable[..., Any],
) -> None:
    erro = getattr(erros, classe)("", error_code=codigo)
    _roteiro(t7, etapa, erro)
    _guarda_contadores(t7, ctx, run)


@given(parsers.re(rf"que não há handler registrado para a etapa {ETAPA_RE}"))
def _dado_sem_handler(etapa: str, t7: T7State) -> None:
    del t7.handlers[Step[etapa]]


@given(
    parsers.re(
        rf"o item {ETAPA_RE} PENDING com nova tentativa agendada "
        r"para daqui a (?P<segundos>\d+) segundos"
    )
)
def _dado_item_agendado(
    etapa: str,
    segundos: str,
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    run: Callable[..., Any],
) -> None:
    empresa = t7.empresas["empresa"]
    agora = t7.deps.clock.now()

    async def _go() -> None:
        async with fabrica() as s:
            await lotes.poe_itens(
                s,
                ctx.job_id,
                [empresa],
                Step[etapa],
                next_retry_at=agora + timedelta(seconds=int(segundos)),
                now=agora,
            )
            await s.commit()

    run(_go())


# ---------------------------------------------------------------------------------------------
# Quando


@given(parsers.re(r"o relógio avança (?P<segundos>\d+) segundos"))
def _quando_relogio_avanca(segundos: str, t7: T7State) -> None:
    t7.deps.clock.advance(int(segundos))


# ---------------------------------------------------------------------------------------------
# Então


def _agendamento(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> float:
    """Segundos entre o relógio e `next_retry_at` do único item da empresa."""
    item = _item_da_empresa(t7, ctx, run)
    assert item.next_retry_at is not None, "o item não tem nova tentativa agendada"
    return float((item.next_retry_at - t7.deps.clock.now()).total_seconds())


def _item_da_empresa(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> Any:
    empresa = t7.empresas["empresa"]
    itens = run(_banco.itens(t7.deps.session_factory, ctx.job_id))
    achados = [i for i in itens if i.company_id == empresa and i.step == Step.REGISTRY]
    assert len(achados) == 1, f"esperava 1 item REGISTRY da empresa, achei {len(achados)}"
    return achados[0]


@then(parsers.re(r'o item volta a PENDING com o código "(?P<codigo>[^"]*)"'))
def _entao_volta_pending(
    codigo: str, t7: T7State, ctx: ScenarioState, run: Callable[..., Any]
) -> None:
    item = _item_da_empresa(t7, ctx, run)
    assert item.status == JobItemStatus.PENDING
    assert item.error_code == codigo


@then(
    parsers.re(
        r"a nova tentativa fica agendada entre (?P<minimo>\d+) e (?P<maximo>\d+) segundos à frente"
    )
)
def _entao_agendada_entre(
    minimo: str, maximo: str, t7: T7State, ctx: ScenarioState, run: Callable[..., Any]
) -> None:
    delta = _agendamento(t7, ctx, run)
    assert int(minimo) <= delta < int(maximo), f"agendada em {delta} s"


@then(
    parsers.re(
        r"a nova tentativa fica agendada para pelo menos (?P<segundos>\d+) segundos à frente"
    )
)
def _entao_agendada_pelo_menos(
    segundos: str, t7: T7State, ctx: ScenarioState, run: Callable[..., Any]
) -> None:
    assert _agendamento(t7, ctx, run) >= int(segundos)


@then("a nova tentativa fica agendada para no máximo RETRY_AFTER_MAX_SECONDS segundos à frente")
def _entao_agendada_no_maximo(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    assert _agendamento(t7, ctx, run) <= RETRY_AFTER_MAX_SECONDS


@then(parsers.re(r'o contador "(?P<chave>[^"]*)" do job aumenta em (?P<n>\d+)'))
def _entao_contador_aumenta(
    chave: str, n: str, t7: T7State, ctx: ScenarioState, run: Callable[..., Any]
) -> None:
    antes = t7.antes.get("contadores", {}).get(chave, 0)
    agora = _job(t7, ctx, run).counters.get(chave, 0)
    assert agora - antes == int(n)


@then(parsers.re(r"o item REGISTRY fica DONE com (?P<n>\d+) tentativas contadas"))
def _entao_done_com_tentativas(
    n: str, t7: T7State, ctx: ScenarioState, run: Callable[..., Any]
) -> None:
    item = _item_da_empresa(t7, ctx, run)
    assert item.status == JobItemStatus.DONE
    assert item.attempt_count == int(n)


@then("o worker continua processando outros itens")
def _entao_continua_outros(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    outra = t7.extra["outra_empresa"]
    itens = run(_banco.itens(t7.deps.session_factory, ctx.job_id))
    achados = [i for i in itens if i.company_id == outra and i.step == Step.REGISTRY]
    assert len(achados) == 1
    assert achados[0].status == JobItemStatus.DONE
