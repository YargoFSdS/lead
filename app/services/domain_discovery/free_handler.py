"""Etapa DOMAIN_FREE (stub da Fase 0; T3 substitui). Spec 00, §5.9."""

from app.domain.deps import Deps
from app.domain.enums import Step
from app.domain.ports import StepHandler
from app.services._stub import PassThroughHandler


def build_handler(deps: Deps) -> StepHandler:
    return PassThroughHandler(Step.DOMAIN_FREE)
