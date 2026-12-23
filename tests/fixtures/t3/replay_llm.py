"""Dublê de TESTE do protocolo LlmClient (spec 03, §9). Nunca é código de produção.

Devolve, em cada chamada, o `raw` de uma fixture de `tests/fixtures/t3/llm/`, validado
com o esquema pedido pelo chamador (`schema.model_validate_json`), e registra as mensagens
recebidas em `calls` para os `Então` da trilha.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError

from app.providers.llm.base import LlmCompletion, LlmUsage


class ReplayLlmClient:
    provider: str = "openai"

    def __init__(self, *, raw: str, refused: bool = False, usage: LlmUsage | None = None) -> None:
        self.raw = raw
        self.refused = refused
        self.usage = usage if usage is not None else LlmUsage(input_tokens=412, output_tokens=58)
        self.calls: list[dict[str, Any]] = []
        self._pending_error: BaseException | None = None

    @classmethod
    def from_file(cls, path: Path) -> ReplayLlmClient:
        dados = json.loads(path.read_text(encoding="utf-8"))
        usage = dados["usage"]
        return cls(
            raw=dados["raw"],
            refused=bool(dados["refused"]),
            usage=LlmUsage(
                input_tokens=usage["input_tokens"], output_tokens=usage["output_tokens"]
            ),
        )

    def fail_next(self, error: BaseException) -> None:
        self._pending_error = error

    async def complete_structured(
        self,
        *,
        system: str,
        user: str,
        schema: type[BaseModel],
        model: str,
        max_output_tokens: int,
    ) -> LlmCompletion:
        self.calls.append(
            {"system": system, "user": user, "model": model, "max_output_tokens": max_output_tokens}
        )
        if self._pending_error is not None:
            erro, self._pending_error = self._pending_error, None
            raise erro
        parsed: BaseModel | None = None
        if not self.refused:
            try:
                parsed = schema.model_validate_json(self.raw)
            except ValidationError:
                parsed = None
        return LlmCompletion(parsed=parsed, refused=self.refused, usage=self.usage, model=model)
