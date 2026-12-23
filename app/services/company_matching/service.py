"""Serviço do matcher: elegibilidade, cobrança, chamada, portão, persistência (spec 03, R40–R50)."""

import logging
from collections.abc import Mapping

from app.core.errors import ProviderRateLimitedError
from app.domain.constants import OPERATION_MATCH
from app.domain.deps import Deps
from app.domain.enums import DecidedBy
from app.domain.models import StepContext
from app.repositories import company_domains as links_repo
from app.repositories.models import CompanyRow
from app.repositories.types import LinkDecision
from app.services.company_matching.dossier import build_dossiers, build_identity, detect_injection
from app.services.domain_discovery import queries
from app.services.domain_discovery.blocklist import Blocklist
from app.services.domain_discovery.constants import MATCHER_MAX_CANDIDATES, RULE_VERSION
from app.services.domain_discovery.views import EvidenceView, LinkView

logger = logging.getLogger(__name__)

_INJECTION_REASON = "PROMPT_INJECTION_SUSPECTED"


class MatchingService:
    def __init__(self, deps: Deps, *, blocklist: Blocklist) -> None:
        self._deps = deps
        self._blocklist = blocklist

    async def run(self, ctx: StepContext, company: CompanyRow) -> Mapping[str, int]:
        eligible = await self._eligible(company)
        if not eligible:
            return {}
        dossiers = build_dossiers(eligible)
        identity = build_identity(company)
        matcher = self._deps.matcher
        try:
            async with (
                self._deps.budget.charge(
                    job_id=ctx.job_id,
                    provider=matcher.name,
                    operation=OPERATION_MATCH,
                    units=1,
                ),
                self._deps.rate_limits.provider(matcher.name),
            ):
                results = await matcher.match(identity, dossiers)
        except ProviderRateLimitedError as error:
            if error.retry_after_seconds is not None:
                self._deps.rate_limits.defer_provider(matcher.name, error.retry_after_seconds)
            raise
        if results:
            raise NotImplementedError("T3: MatchingService.gravar")
        return {}

    async def _eligible(self, company: CompanyRow) -> list[tuple[LinkView, list[EvidenceView]]]:
        """R40 e R42 (item 2): até `MATCHER_MAX_CANDIDATES`, sem blocklist nem suspeitos."""
        skipped: set[object] = set()
        while True:
            async with self._deps.session_factory() as session:
                links = await queries.matcher_eligible_links(
                    session, company.id, limit=MATCHER_MAX_CANDIDATES + len(skipped)
                )
                pairs = [
                    (link, await queries.link_evidence(session, link.link_id))
                    for link in links
                    if link.link_id not in skipped
                    and self._blocklist.category_of(link.fqdn) is None
                ]
            pairs = pairs[:MATCHER_MAX_CANDIDATES]
            suspects = [
                link
                for link, evidence in pairs
                if any(detect_injection(item.excerpt) for item in evidence)
            ]
            if not suspects:
                return pairs
            await self._flag_injection(company, suspects)
            skipped.update(link.link_id for link in suspects)
            skipped.update(
                link.link_id for link in links if self._blocklist.category_of(link.fqdn) is not None
            )

    async def _flag_injection(self, company: CompanyRow, suspects: list[LinkView]) -> None:
        now = self._deps.clock.now()
        async with self._deps.session_factory() as session, session.begin():
            for link in suspects:
                await links_repo.decide_link(
                    session,
                    LinkDecision(
                        company_id=company.id,
                        domain_id=link.domain_id,
                        kind=link.kind,
                        source=link.source,
                        status=link.status,
                        decided_by=DecidedBy.RULE,
                        rule_version=link.rule_version or RULE_VERSION,
                        reasons=(*link.reasons, _INJECTION_REASON),
                    ),
                    now=now,
                )
        for link in suspects:
            logger.info(
                "matcher.injection_suspected",
                extra={
                    "company_id": str(company.id),
                    "domain_id": str(link.domain_id),
                    "domain": link.fqdn,
                },
            )
