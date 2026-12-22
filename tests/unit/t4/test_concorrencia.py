"""Relógio quieto e sessões serializadas do arnês da etapa CONTACTS (T4-21)."""

from __future__ import annotations

import asyncio
from typing import Any

from app.core.clock import FrozenClock
from tests.fixtures.t4.concorrencia import QuietSleepClock, SerializedSessions


async def test_sleep_so_anota_e_nao_avanca(clock: FrozenClock) -> None:
    quieto = QuietSleepClock(clock)
    antes, antes_mono = quieto.now(), quieto.monotonic()
    await quieto.sleep(5)
    assert quieto.now() == antes
    assert quieto.monotonic() == antes_mono
    assert quieto.slept == [5]


async def test_avanco_do_relogio_base_aparece(clock: FrozenClock) -> None:
    quieto = QuietSleepClock(clock)
    inicio, inicio_mono = quieto.now(), quieto.monotonic()
    clock.advance(10)
    assert (quieto.now() - inicio).total_seconds() == 10
    assert quieto.monotonic() - inicio_mono == 10


class _SessaoFalsa:
    def __init__(self, eventos: list[str], nome: int) -> None:
        self._eventos = eventos
        self._nome = nome

    async def close(self) -> None:
        self._eventos.append(f"fecha{self._nome}")


class _SessaoFalsaCm:
    def __init__(self, eventos: list[str], nome: int) -> None:
        self._sessao = _SessaoFalsa(eventos, nome)
        self._eventos = eventos
        self._nome = nome

    async def __aenter__(self) -> _SessaoFalsa:
        self._eventos.append(f"abre{self._nome}")
        return self._sessao

    async def __aexit__(self, *exc: object) -> None:
        await self._sessao.close()


async def test_sessoes_nunca_ficam_abertas_ao_mesmo_tempo() -> None:
    eventos: list[str] = []
    contador = iter(range(10))

    def fabrica() -> Any:
        return _SessaoFalsaCm(eventos, next(contador))

    sessoes = SerializedSessions(fabrica)

    async def usa() -> None:
        async with sessoes() as _:
            await asyncio.sleep(0)
            await asyncio.sleep(0)

    await asyncio.gather(usa(), usa(), usa())
    assert eventos == ["abre0", "fecha0", "abre1", "fecha1", "abre2", "fecha2"]


async def test_trava_e_solta_quando_o_corpo_levanta() -> None:
    eventos: list[str] = []
    sessoes = SerializedSessions(lambda: _SessaoFalsaCm(eventos, 0))
    try:
        async with sessoes() as _:
            raise RuntimeError("falha")
    except RuntimeError:
        pass
    async with asyncio.timeout(1), sessoes() as _:
        pass
    assert eventos.count("abre0") == 2
