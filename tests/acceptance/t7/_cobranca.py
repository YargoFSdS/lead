"""Cobrança aberta numa tarefa própria, para os cenários de orçamento da T7 (R13, R14)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from decimal import Decimal
from typing import Any
from uuid import UUID

from app.core.usage import Charge, report_usage

_ESPERA_MAX = 10.0
MSG_ERRO = "erro do teste"


class CobrancaAberta:
    """Abre `gate.charge(...)` numa tarefa, segura o bloco até `soltar` e então age.

    `acao`: `"nada"`, `"erro"` ou `"uso"` (com `units`/`custo` e, se pedido, `erro_depois`).
    """

    def __init__(
        self,
        gate: Any,
        *,
        job_id: UUID | None,
        provider: str,
        operation: str,
        units: int = 1,
    ) -> None:
        self.gate = gate
        self.job_id = job_id
        self.provider = provider
        self.operation = operation
        self.units = units
        self.entrou = asyncio.Event()
        self.soltar = asyncio.Event()
        self.charge: Charge | None = None
        self.erro_de_entrada: BaseException | None = None
        self.erro_do_bloco: BaseException | None = None
        self.tarefa: asyncio.Task[None] | None = None
        self.acao = "nada"
        self.uso_units: int | None = None
        self.uso_custo: Decimal | None = None
        self.erro_depois = False

    def define_acao(
        self,
        acao: str = "nada",
        *,
        units: int | None = None,
        custo: Decimal | None = None,
        erro_depois: bool = False,
    ) -> None:
        self.acao = acao
        self.uso_units = units
        self.uso_custo = custo
        self.erro_depois = erro_depois

    @property
    def aceita(self) -> bool:
        return self.charge is not None and self.erro_de_entrada is None

    async def _roda(self) -> None:
        dentro = False
        try:
            async with self.gate.charge(
                job_id=self.job_id,
                provider=self.provider,
                operation=self.operation,
                units=self.units,
            ) as charge:
                dentro = True
                self.charge = charge
                self.entrou.set()
                await self.soltar.wait()
                if self.acao == "uso":
                    report_usage(units=self.uso_units, actual_cost_usd=self.uso_custo)
                if self.acao == "erro" or self.erro_depois:
                    raise RuntimeError(MSG_ERRO)
        except asyncio.CancelledError:
            raise
        except Exception as erro:
            if dentro:
                self.erro_do_bloco = erro
            else:
                self.erro_de_entrada = erro

    async def abre(self) -> None:
        """Cria a tarefa e espera `entrou` ou o fim da tarefa."""
        self.tarefa = asyncio.create_task(self._roda())
        aguardando = asyncio.create_task(self.entrou.wait())
        try:
            await asyncio.wait(
                {aguardando, self.tarefa}, timeout=_ESPERA_MAX, return_when=asyncio.FIRST_COMPLETED
            )
        finally:
            aguardando.cancel()
            await asyncio.gather(aguardando, return_exceptions=True)
        if not self.entrou.is_set() and not self.tarefa.done():
            raise AssertionError("a cobrança não abriu nem terminou")

    async def termina(self) -> None:
        """Solta o bloco e espera a tarefa terminar."""
        self.soltar.set()
        if self.tarefa is not None:
            await asyncio.wait({self.tarefa}, timeout=_ESPERA_MAX)

    async def cancela(self) -> None:
        if self.tarefa is not None:
            self.tarefa.cancel()
            await asyncio.gather(self.tarefa, return_exceptions=True)


def abre_todas(run: Callable[..., Any], cobrancas: list[CobrancaAberta]) -> None:
    """Abre todas ao mesmo tempo, no mesmo laço."""

    async def _go() -> None:
        await asyncio.gather(*(c.abre() for c in cobrancas))

    run(_go())
