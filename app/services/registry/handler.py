"""Etapa REGISTRY (stub da Fase 0; T2 substitui). Spec 00, §5.9."""

from app.domain.deps import Deps
from app.domain.enums import Step
from app.domain.models import StepContext, StepResult
from app.domain.ports import StepHandler
from app.services._stub import PassThroughHandler


def build_handler(deps: Deps) -> StepHandler:
    return PassThroughHandler(Step.REGISTRY, deps)


class RegistryStepHandler:
    """Handler real da etapa REGISTRY (spec 02 Parte I, R12). Implementado na T2-12."""

    step: Step = Step.REGISTRY

    def __init__(self, deps: Deps) -> None:
        self.deps = deps

    async def handle(self, ctx: StepContext) -> StepResult:
        raise NotImplementedError("T2: RegistryStepHandler")
