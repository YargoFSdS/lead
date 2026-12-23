"""Decisão de elegibilidade da etapa REGISTRY (spec 02 Parte I, R12). Função pura."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.domain.enums import Eligibility, RegistryStatus, Step
from app.services.registry.errors import REGISTRY_LOAD_STALE, REGISTRY_SNAPSHOT_MISSING


@dataclass(frozen=True, slots=True)
class RegistryDecision:
    """Resultado de `decide_eligibility`. `eligibility` é None quando a etapa falha."""

    eligibility: Eligibility | None
    next_step: Step | None
    counter: str | None
    error_code: str | None


_ACTIVE = RegistryDecision(Eligibility.ELIGIBLE, Step.DOMAIN_FREE, "registry.active", None)
_INACTIVE = RegistryDecision(Eligibility.INELIGIBLE, None, "registry.inactive", None)


def decide_eligibility(
    status: RegistryStatus | None,
    *,
    company_created_at: datetime,
    last_load_at: datetime | None,
) -> RegistryDecision:
    """Aplica a tabela de R12: a primeira condição que casar decide."""
    if status is RegistryStatus.ACTIVE:
        return _ACTIVE
    if status is not None:
        return _INACTIVE
    if last_load_at is None:
        return RegistryDecision(None, None, None, REGISTRY_SNAPSHOT_MISSING)
    if company_created_at > last_load_at:
        return RegistryDecision(None, None, None, REGISTRY_LOAD_STALE)
    return RegistryDecision(Eligibility.NOT_IN_REGISTRY, None, "registry.not_found", None)
