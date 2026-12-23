"""Contrato do cliente de LLM (spec 03, §5)."""

from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel


@dataclass(frozen=True, slots=True)
class LlmUsage:
    input_tokens: int
    output_tokens: int


@dataclass(frozen=True, slots=True)
class LlmCompletion:
    parsed: BaseModel | None  # None em recusa ou saída não interpretável
    refused: bool
    usage: LlmUsage
    model: str


class LlmClient(Protocol):
    provider: str

    async def complete_structured(
        self,
        *,
        system: str,
        user: str,
        schema: type[BaseModel],
        model: str,
        max_output_tokens: int,
    ) -> LlmCompletion: ...
