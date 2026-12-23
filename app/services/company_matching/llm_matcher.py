"""Matcher com LLM (spec 03, R44, R45, R48)."""

from app.core.usage import report_usage
from app.domain.enums import MatchDecision
from app.domain.models import CandidateDossier, CompanyIdentity, MatchResult
from app.providers.llm.base import LlmClient
from app.services.company_matching.prompt import PROMPT_VERSION, PROMPTS, build_user_message
from app.services.company_matching.schema import MatcherOutput
from app.services.company_matching.validation import validate_output
from app.services.domain_discovery.constants import LLM_MAX_OUTPUT_TOKENS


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
        if not candidates:
            return []
        completion = await self._client.complete_structured(
            system=PROMPTS[self._prompt_version],
            user=build_user_message(company, candidates),
            schema=MatcherOutput,
            model=self._model,
            max_output_tokens=LLM_MAX_OUTPUT_TOKENS,
        )
        usage = completion.usage
        report_usage(
            units=1,
            metadata={
                "model": self._model,
                "prompt_version": self._prompt_version,
                "input_tokens": usage.input_tokens if usage else 0,
                "output_tokens": usage.output_tokens if usage else 0,
            },
        )
        parsed = completion.parsed
        results = (
            validate_output(parsed, candidates)
            if not completion.refused and isinstance(parsed, MatcherOutput)
            else None
        )
        if results is None:
            return [
                MatchResult(
                    candidate_id=c.candidate_id,
                    decision=MatchDecision.REVIEW_REQUIRED,
                    confidence=0.0,
                    reasons=("MATCHER_INVALID_RESPONSE",),
                )
                for c in candidates
            ]
        return results
