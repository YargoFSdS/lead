"""Etapa DOMAIN_PAID (stub da Fase 0; T3 substitui). Spec 00, §5.9."""

from collections.abc import Callable

from app.core.normalize import is_free_email_domain
from app.domain.deps import Deps
from app.domain.enums import Step
from app.domain.models import StepContext, StepResult
from app.domain.ports import StepHandler
from app.services._stub import PassThroughHandler
from app.services.domain_discovery.blocklist import Blocklist


def build_handler(deps: Deps) -> StepHandler:
    return PassThroughHandler(Step.DOMAIN_PAID)


class DomainPaidHandler:
    step: Step = Step.DOMAIN_PAID

    def __init__(
        self,
        deps: Deps,
        *,
        blocklist: Blocklist,
        is_free_email: Callable[[str], bool] = is_free_email_domain,
    ) -> None:
        self._deps = deps
        self._blocklist = blocklist
        self._is_free_email = is_free_email

    async def handle(self, ctx: StepContext) -> StepResult:
        raise NotImplementedError("T3: DomainPaidHandler.handle")
