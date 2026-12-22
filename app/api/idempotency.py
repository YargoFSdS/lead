"""Idempotência de `POST /jobs` (spec 08, §6 R6). Funções puras: sem banco, sem HTTP."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Final
from uuid import UUID

from app.api.errors import api_error

IDEMPOTENCY_KEY_RE: Final = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")


class Replay(StrEnum):
    CREATED = "CREATED"
    REPLAY = "REPLAY"
    CONFLICT = "CONFLICT"


@dataclass(frozen=True, slots=True)
class Fingerprint:
    import_id: UUID
    max_companies: int | None
    budget_usd: Decimal
    options: tuple[bool, bool, bool]


def validate_idempotency_key(raw: str | None) -> str:
    """Devolve a chave ou levanta 400. Não ecoa a chave na mensagem (R2)."""
    if raw is None:
        raise api_error("API_IDEMPOTENCY_KEY_REQUIRED")
    # fullmatch: `$` aceitaria "chave\n"; fullmatch exige o texto inteiro.
    if IDEMPOTENCY_KEY_RE.fullmatch(raw) is None:
        raise api_error("API_IDEMPOTENCY_KEY_INVALID")
    return raw


def fingerprint(
    import_id: UUID,
    max_companies: int | None,
    budget_usd: Decimal,
    *,
    search: bool,
    llm: bool,
    email: bool,
) -> Fingerprint:
    """Impressão digital do pedido (R6). `Decimal` compara por valor: "20" == "20.00"."""
    return Fingerprint(
        import_id=import_id,
        max_companies=max_companies,
        budget_usd=budget_usd,
        options=(search, llm, email),
    )


def decide(created: bool, requested: Fingerprint, existing: Fingerprint | None) -> Replay:
    """Chave nova é CREATED; chave existente com a mesma impressão é REPLAY; o resto, CONFLICT."""
    if created:
        return Replay.CREATED
    if existing is not None and existing == requested:
        return Replay.REPLAY
    return Replay.CONFLICT
