"""Serviço do matcher: elegibilidade, cobrança, chamada, portão, persistência (spec 03, R40–R50)."""

from collections.abc import Mapping

from app.domain.deps import Deps
from app.domain.models import StepContext
from app.repositories.models import CompanyRow
from app.services.domain_discovery.blocklist import Blocklist


class MatchingService:
    def __init__(self, deps: Deps, *, blocklist: Blocklist) -> None:
        self._deps = deps
        self._blocklist = blocklist

    async def run(self, ctx: StepContext, company: CompanyRow) -> Mapping[str, int]:
        raise NotImplementedError("T3: MatchingService.run")
