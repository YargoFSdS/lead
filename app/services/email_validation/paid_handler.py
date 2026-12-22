"""Etapa VALIDATE_PAID (spec 06, §5.4). Esqueleto da T6-08.

`build_handler` segue no stub até a T6-23 (P2).
"""

from app.domain.deps import Deps
from app.domain.enums import Step
from app.domain.models import StepContext, StepResult
from app.domain.ports import StepHandler
from app.services._stub import PassThroughHandler


class ValidatePaidHandler:
    step: Step = Step.VALIDATE_PAID

    def __init__(self, deps: Deps) -> None:
        self._deps = deps

    async def handle(self, ctx: StepContext) -> StepResult:
        raise NotImplementedError("T6: ValidatePaidHandler.handle")


def build_handler(deps: Deps) -> StepHandler:
    return PassThroughHandler(Step.VALIDATE_PAID)
