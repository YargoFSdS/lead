"""Etapa CONTACTS (stub da Fase 0; T4 substitui). Spec 00, §5.9.

`ContactsStepHandler` é o handler real da T4 (esqueleto na T4-19; corpo nas T4-39 a T4-41).
`build_handler` continua devolvendo o stub até a T4-42.
"""

from app.domain.deps import Deps
from app.domain.enums import Step
from app.domain.models import StepContext, StepResult
from app.domain.ports import StepHandler
from app.services._stub import PassThroughHandler
from app.services.crawling.crawler import DomainCrawler


def build_handler(deps: Deps) -> StepHandler:
    return PassThroughHandler(Step.CONTACTS)


class ContactsStepHandler:
    step: Step = Step.CONTACTS

    def __init__(self, deps: Deps) -> None:
        self._deps = deps
        self._crawler = DomainCrawler(fetcher=deps.fetcher, settings=deps.settings)

    async def handle(self, ctx: StepContext) -> StepResult:
        raise NotImplementedError("T4: handle")
