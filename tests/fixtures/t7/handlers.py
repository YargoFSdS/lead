"""Handlers falsos da T7: roteiro por empresa, bloqueio e cobrança."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from app.domain.enums import Step, StepOutcome
from app.domain.models import StepContext, StepResult
from app.domain.pipeline import DEFAULT_NEXT


@dataclass
class Medidor:
    """Mede a simultaneidade de execução dos handlers de um cenário."""

    max_total: int = 0
    max_por_empresa: int = 0
    inicios: list[tuple[UUID, Step]] = field(default_factory=list)
    terminos: list[tuple[UUID, Step]] = field(default_factory=list)
    _total: int = 0
    _por_empresa: dict[UUID, int] = field(default_factory=dict)

    def entra(self, company_id: UUID, step: Step) -> None:
        self.inicios.append((company_id, step))
        self._total += 1
        self._por_empresa[company_id] = self._por_empresa.get(company_id, 0) + 1
        self.max_total = max(self.max_total, self._total)
        self.max_por_empresa = max(self.max_por_empresa, self._por_empresa[company_id])

    def sai(self, company_id: UUID, step: Step) -> None:
        self.terminos.append((company_id, step))
        self._total -= 1
        self._por_empresa[company_id] -= 1


class ScriptedHandler:
    """Roteiro por (empresa, tentativa); o último resultado se repete."""

    def __init__(
        self,
        step: Step,
        *,
        default: StepResult | None = None,
        medidor: Medidor | None = None,
    ) -> None:
        self.step = step
        self.medidor = medidor if medidor is not None else Medidor()
        self.calls: list[StepContext] = []
        self._default = default or StepResult(
            outcome=StepOutcome.DONE, next_step=DEFAULT_NEXT[step]
        )
        self._scripts: dict[UUID | None, tuple[StepResult | BaseException, ...]] = {}

    def script(self, *outcomes: StepResult | BaseException, company_id: UUID | None = None) -> None:
        self._scripts[company_id] = outcomes

    def executions(self, company_id: UUID | None = None) -> int:
        return sum(1 for c in self.calls if company_id is None or c.company_id == company_id)

    def _outcome_for(self, ctx: StepContext) -> StepResult | BaseException:
        outcomes = self._scripts.get(ctx.company_id) or self._scripts.get(None)
        if not outcomes:
            return self._default
        return outcomes[min(ctx.attempt, len(outcomes)) - 1]

    async def _body(self, ctx: StepContext) -> StepResult:
        outcome = self._outcome_for(ctx)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    async def handle(self, ctx: StepContext) -> StepResult:
        self.calls.append(ctx)
        self.medidor.entra(ctx.company_id, ctx.step)
        try:
            await asyncio.sleep(0)  # cede a vez entre entrar e sair
            return await self._body(ctx)
        finally:
            self.medidor.sai(ctx.company_id, ctx.step)


class BlockingHandler(ScriptedHandler):
    """Segura em `release` as empresas de `only` (None = todas)."""

    def __init__(
        self,
        step: Step,
        *,
        only: set[UUID] | None = None,
        default: StepResult | None = None,
        medidor: Medidor | None = None,
    ) -> None:
        super().__init__(step, default=default, medidor=medidor)
        self.only = only
        self.started = 0
        self.release = asyncio.Event()

    async def _body(self, ctx: StepContext) -> StepResult:
        if self.only is None or ctx.company_id in self.only:
            self.started += 1
            await self.release.wait()
        return await super()._body(ctx)


class ChargingHandler(ScriptedHandler):
    """Abre uma cobrança no gate antes de devolver o resultado."""

    def __init__(
        self,
        step: Step,
        budget: Any,
        *,
        provider: str,
        operation: str,
        units: int = 1,
        report: dict[str, Any] | None = None,
        hold: asyncio.Event | None = None,
        default: StepResult | None = None,
        medidor: Medidor | None = None,
    ) -> None:
        super().__init__(step, default=default, medidor=medidor)
        self.budget = budget
        self.provider = provider
        self.operation = operation
        self.units = units
        self.report = report
        self.hold = hold
        self.paid_calls = 0

    async def _body(self, ctx: StepContext) -> StepResult:
        async with self.budget.charge(
            job_id=ctx.job_id,
            provider=self.provider,
            operation=self.operation,
            units=self.units,
        ) as charge:
            self.paid_calls += 1
            if self.hold is not None:
                await self.hold.wait()
            if self.report is not None:
                charge.report(**self.report)
            return await super()._body(ctx)
