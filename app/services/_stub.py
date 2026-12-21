"""Handler de passagem dos stubs da Fase 0 (spec 00, §5.9). Removido na Fase 2."""

from app.domain.deps import Deps
from app.domain.enums import Eligibility, Step, StepOutcome
from app.domain.models import StepContext, StepResult
from app.domain.pipeline import DEFAULT_NEXT
from app.repositories import companies as companies_repo


class PassThroughHandler:
    step: Step

    def __init__(self, step: Step, deps: Deps | None = None) -> None:
        self.step = step
        self._deps = deps

    async def handle(self, ctx: StepContext) -> StepResult:
        if self._deps is not None:
            await _marca_elegivel(self._deps, ctx)
        return StepResult(outcome=StepOutcome.DONE, next_step=DEFAULT_NEXT[self.step])


async def _marca_elegivel(deps: Deps, ctx: StepContext) -> None:
    # Efeito do stub de REGISTRY (spec 00, §5.9): sem ele a exportação ficaria vazia.
    async with deps.session_factory() as session, session.begin():
        empresa = await companies_repo.get_company(session, ctx.company_id)
        if empresa is not None and empresa.eligibility == Eligibility.PENDING:
            await companies_repo.set_eligibility(
                session, ctx.company_id, Eligibility.ELIGIBLE, now=deps.clock.now()
            )
