"""Cliente OpenAI de saída estruturada (spec 03, §6.9)."""

from pydantic import BaseModel

from app.providers.llm.base import LlmCompletion


class OpenAIStructuredClient:
    provider: str = "openai"

    def __init__(self, api_key: str) -> None:
        self._api_key = api_key

    async def complete_structured(
        self,
        *,
        system: str,
        user: str,
        schema: type[BaseModel],
        model: str,
        max_output_tokens: int,
    ) -> LlmCompletion:
        raise NotImplementedError("T3: OpenAIStructuredClient.complete_structured")
