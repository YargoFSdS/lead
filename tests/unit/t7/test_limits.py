"""Limites I da T7 (T7-14): um por host (R19) e exclusividade por chave (R25)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest

from app.core.clock import FrozenClock
from app.domain.constants import ProviderLimit
from app.worker.limits import InMemoryRateLimits


def _limits(max_hosts: int = 100) -> InMemoryRateLimits:
    clock = FrozenClock(datetime(2026, 12, 22, tzinfo=UTC))
    return InMemoryRateLimits(clock=clock, max_hosts=max_hosts)


async def _yield() -> None:
    for _ in range(5):
        await asyncio.sleep(0)


async def _blocked(limits_cm: object) -> bool:
    """True se a entrada não completa (usa `wait_for` curto, sem depender de ordem)."""
    cm = limits_cm
    try:
        await asyncio.wait_for(cm.__aenter__(), 0.01)  # type: ignore[attr-defined]
    except TimeoutError:
        return True
    await cm.__aexit__(None, None, None)  # type: ignore[attr-defined]
    return False


async def test_host_normaliza_caixa_ponto_e_espaco() -> None:
    rl = _limits()
    async with rl.host("Exemplo.Example."):
        assert await _blocked(rl.host("exemplo.example"))
        assert await _blocked(rl.host(" exemplo.example "))


async def test_hosts_diferentes_nao_se_bloqueiam() -> None:
    rl = _limits()
    async with rl.host("a.example"):
        async with asyncio.timeout(1):
            async with rl.host("b.example"):
                pass


async def test_reentrada_com_wait_for_levanta_timeout() -> None:
    rl = _limits()

    async def inner() -> None:
        async with rl.host("a.example"):
            await asyncio.wait_for(_enter(rl), 0.01)

    async def _enter(r: InMemoryRateLimits) -> None:
        async with r.host("a.example"):
            pass  # pragma: no cover

    with pytest.raises(TimeoutError):
        await inner()


async def test_tres_tarefas_no_mesmo_host_uma_por_vez() -> None:
    rl = _limits()
    dentro = 0
    maximo = 0
    passaram = 0

    async def tarefa() -> None:
        nonlocal dentro, maximo, passaram
        async with rl.host("x.example"):
            dentro += 1
            maximo = max(maximo, dentro)
            await asyncio.sleep(0)
            dentro -= 1
            passaram += 1

    await asyncio.gather(*(tarefa() for _ in range(3)))
    assert maximo == 1
    assert passaram == 3


async def test_saida_por_excecao_devolve_a_passagem() -> None:
    rl = _limits()
    with pytest.raises(RuntimeError):
        async with rl.host("a.example"):
            raise RuntimeError("boom")
    assert not await _blocked(rl.host("a.example"))


async def test_saida_por_cancelamento_devolve_a_passagem() -> None:
    rl = _limits()
    entrou = asyncio.Event()

    async def dono() -> None:
        async with rl.host("a.example"):
            entrou.set()
            await asyncio.Event().wait()

    t = asyncio.create_task(dono())
    await entrou.wait()
    t.cancel()
    with pytest.raises(asyncio.CancelledError):
        await t
    assert not await _blocked(rl.host("a.example"))


async def test_max_hosts_limita_o_mapa() -> None:
    rl = _limits(max_hosts=3)
    for i in range(4):
        async with rl.host(f"h{i}.example"):
            pass
    assert len(rl._hosts) <= 3
    for i in range(1000):
        async with rl.host(f"x{i}.example"):
            pass
    assert len(rl._hosts) <= 3


async def test_host_ocupado_nunca_e_removido() -> None:
    rl = _limits(max_hosts=2)
    async with rl.host("ocupado.example"):
        for i in range(10):
            async with rl.host(f"h{i}.example"):
                pass
        assert "ocupado.example" in rl._hosts
        assert await _blocked(rl.host("ocupado.example"))


async def test_host_com_fila_nunca_e_removido() -> None:
    rl = _limits(max_hosts=1)
    liberar = asyncio.Event()
    entrou = asyncio.Event()
    ordem: list[str] = []

    async def dono() -> None:
        async with rl.host("a.example"):
            entrou.set()
            await liberar.wait()
            ordem.append("dono")

    async def espera() -> None:
        async with rl.host("a.example"):
            ordem.append("fila")

    t1 = asyncio.create_task(dono())
    await entrou.wait()
    t2 = asyncio.create_task(espera())
    await _yield()
    for i in range(5):
        async with rl.host(f"o{i}.example"):
            pass
    assert "a.example" in rl._hosts
    liberar.set()
    await asyncio.gather(t1, t2)
    assert ordem == ["dono", "fila"]


async def test_exclusive_nao_ocupa_host_nem_provider() -> None:
    rl = _limits()
    async with rl.exclusive("a"):
        async with asyncio.timeout(1):
            async with rl.host("a"):
                pass


async def test_exclusive_nao_toca_o_mapa_de_hosts() -> None:
    rl = _limits()
    async with rl.exclusive("a"):
        assert "a" not in rl._hosts


async def test_exclusive_compara_string_exata() -> None:
    rl = _limits()
    async with rl.exclusive("A"):
        async with asyncio.timeout(1):
            async with rl.exclusive("a"):
                pass


async def test_exclusive_bloqueia_mesma_chave_e_nao_reentra() -> None:
    rl = _limits()
    async with rl.exclusive("crawl:d1"):
        assert await _blocked(rl.exclusive("crawl:d1"))


async def test_exclusive_tres_tarefas_uma_por_vez() -> None:
    rl = _limits()
    dentro = 0
    maximo = 0

    async def tarefa() -> None:
        nonlocal dentro, maximo
        async with rl.exclusive("crawl:d1"):
            dentro += 1
            maximo = max(maximo, dentro)
            await asyncio.sleep(0)
            dentro -= 1

    await asyncio.gather(*(tarefa() for _ in range(3)))
    assert maximo == 1
    assert rl._exclusive == {}


async def test_exclusive_cancelar_quem_espera_nao_prende_a_chave() -> None:
    rl = _limits()
    liberar = asyncio.Event()
    entrou = asyncio.Event()

    async def dono() -> None:
        async with rl.exclusive("k"):
            entrou.set()
            await liberar.wait()

    async def espera() -> None:
        async with rl.exclusive("k"):
            pass  # pragma: no cover

    t1 = asyncio.create_task(dono())
    await entrou.wait()
    t2 = asyncio.create_task(espera())
    await _yield()
    t2.cancel()
    with pytest.raises(asyncio.CancelledError):
        await t2
    liberar.set()
    await t1
    assert rl._exclusive == {}
    assert not await _blocked(rl.exclusive("k"))


async def test_exclusive_erro_devolve_e_limpa() -> None:
    rl = _limits()
    with pytest.raises(RuntimeError):
        async with rl.exclusive("dns:d1"):
            raise RuntimeError("boom")
    assert rl._exclusive == {}
    async with rl.exclusive("dns:d1"):
        pass


async def test_exclusive_mil_chaves_nao_deixam_resto() -> None:
    rl = _limits()
    for i in range(1000):
        async with rl.exclusive(f"k{i}"):
            pass
    assert rl._exclusive == {}


# --- T7-15: ritmo por provedor (R20) e adiamento ---------------------------


def _prov(
    limit: ProviderLimit | None = None, name: str = "p"
) -> tuple[InMemoryRateLimits, FrozenClock]:
    clock = FrozenClock(datetime(2026, 12, 22, tzinfo=UTC))
    limits = {name: limit} if limit is not None else {}
    return InMemoryRateLimits(clock=clock, provider_limits=limits), clock


async def _pass(rl: InMemoryRateLimits, name: str = "p") -> None:
    async with rl.provider(name):
        pass


async def test_balde_comeca_cheio_e_a_terceira_dorme_um_sobre_rate() -> None:
    rl, clock = _prov(ProviderLimit(2.0, 2, 10))
    await _pass(rl)
    await _pass(rl)
    assert clock.slept == []
    await _pass(rl)
    assert clock.slept == [pytest.approx(0.5)]


async def test_balde_nao_acumula_alem_do_burst() -> None:
    rl, clock = _prov(ProviderLimit(2.0, 2, 10))
    await _pass(rl)
    clock.advance(100)
    for _ in range(2):
        await _pass(rl)
    assert clock.slept == []
    await _pass(rl)
    assert clock.slept == [pytest.approx(0.5)]


async def test_seis_tarefas_ao_longo_de_dois_segundos() -> None:
    rl, clock = _prov(ProviderLimit(2.0, 2, 10))
    await asyncio.gather(*(_pass(rl) for _ in range(6)))
    assert clock.monotonic() == pytest.approx(2.0)
    assert sum(clock.slept) == pytest.approx(2.0)


async def test_max_concurrency_nunca_excede_e_semaforo_volta() -> None:
    rl, _ = _prov(ProviderLimit(1000.0, 1000, 2))
    dentro = maximo = 0

    async def tarefa(falha: bool) -> None:
        nonlocal dentro, maximo
        async with rl.provider("p"):
            dentro += 1
            maximo = max(maximo, dentro)
            await _yield()
            dentro -= 1
            if falha:
                raise RuntimeError("x")

    res = await asyncio.gather(*(tarefa(i % 2 == 0) for i in range(6)), return_exceptions=True)
    assert maximo == 2
    assert sum(isinstance(r, RuntimeError) for r in res) == 3
    async with asyncio.timeout(1):
        async with rl.provider("p"), rl.provider("p"):
            pass


async def test_cancelar_quem_espera_token_nao_consome_token_nem_prende_semaforo() -> None:
    class _Slow(FrozenClock):
        async def sleep(self, seconds: float) -> None:
            self.slept.append(seconds)
            await asyncio.sleep(3600)  # cancelável, sem avançar o relógio

    slow = _Slow(datetime(2026, 12, 22, tzinfo=UTC))
    rl2 = InMemoryRateLimits(clock=slow, provider_limits={"p": ProviderLimit(1.0, 1, 1)})
    await _pass(rl2)
    t = asyncio.create_task(_pass(rl2))
    await _yield()
    assert slow.slept
    t.cancel()
    with pytest.raises(asyncio.CancelledError):
        await t
    slow.advance(1)  # um token inteiro: cancelamento não gastou nada nem prendeu o semáforo
    async with asyncio.timeout(1):
        await _pass(rl2)


async def test_defer_provider_bloqueia_ate_o_instante() -> None:
    rl, clock = _prov(ProviderLimit(10.0, 10, 10))
    rl.defer_provider("p", 30)
    await _pass(rl)
    assert clock.monotonic() >= 30


async def test_defer_menor_nao_encurta_o_maior() -> None:
    rl, clock = _prov(ProviderLimit(10.0, 10, 10))
    rl.defer_provider("p", 30)
    rl.defer_provider("p", 5)
    await _pass(rl)
    assert clock.monotonic() >= 30


async def test_defer_abusivo_e_limitado_ao_teto() -> None:
    rl, clock = _prov(ProviderLimit(10.0, 10, 10))
    rl.defer_provider("p", 86400)
    await _pass(rl)
    assert 3600 <= clock.monotonic() <= 3600 + 1


@pytest.mark.parametrize("valor", [0, -1, float("nan"), float("inf"), float("-inf")])
async def test_defer_invalido_e_ignorado(valor: float) -> None:
    rl, clock = _prov(ProviderLimit(10.0, 10, 10))
    rl.defer_provider("p", valor)
    await _pass(rl)
    assert clock.slept == []


async def test_provedor_desconhecido_usa_default() -> None:
    rl, clock = _prov(None, "outro")
    await asyncio.gather(*(_pass(rl, "x") for _ in range(3)))
    assert clock.slept == [pytest.approx(1.0), pytest.approx(1.0)]
    assert clock.monotonic() == pytest.approx(2.0)


async def test_provedores_sao_independentes() -> None:
    rl, clock = _prov(ProviderLimit(1.0, 1, 1))
    await _pass(rl, "a")
    await _pass(rl, "b")
    assert clock.slept == []


async def test_toda_espera_e_clock_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    async def proibido(*_: object, **__: object) -> None:
        raise AssertionError("asyncio.sleep real")

    rl, clock = _prov(ProviderLimit(1.0, 1, 1))
    await _pass(rl)
    monkeypatch.setattr(asyncio, "sleep", proibido)
    await _pass(rl)
    assert clock.slept == [pytest.approx(1.0)]
