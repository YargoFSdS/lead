"""Limites I da T7 (T7-14): um por host (R19) e exclusividade por chave (R25)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest

from app.core.clock import FrozenClock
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
