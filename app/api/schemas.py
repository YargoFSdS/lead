"""Modelos Pydantic da API (spec 08, §5.2). Nesta etapa, só a base dos modelos."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class ApiModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)
