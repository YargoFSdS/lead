"""Matcher com LLM (spec 03, R44, R45, R48)."""

from app.domain.models import CandidateDossier, CompanyIdentity, MatchResult
from app.providers.llm.base import LlmClient
from app.services.company_matching.prompt import PROMPT_VERSION


class LlmCompanyMatcher:
    name: str

    def __init__(
        self, client: LlmClient, *, model: str, prompt_version: str = PROMPT_VERSION
    ) -> None:
        self._client = client
        self._model = model
        self._prompt_version = prompt_version
        self.name = client.provider

    async def match(
        self, company: CompanyIdentity, candidates: list[CandidateDossier]
    ) -> list[MatchResult]:
        raise NotImplementedError("T3: LlmCompanyMatcher.match")
