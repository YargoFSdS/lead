"""Núcleo por valor da etapa VALIDATE_PAID (spec 06, §5.4 e §6, R11 a R17). Esqueleto da T6-08."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from app.domain.deps import Deps
from app.domain.enums import EmailCheckStatus
from app.domain.models import StepContext

if TYPE_CHECKING:
    from app.services.email_validation.free_checks import ContactValue

# R16: estados que o provedor pode devolver e que são gravados.
PROVIDER_STATES: frozenset[EmailCheckStatus] = frozenset(
    {
        EmailCheckStatus.DELIVERABLE,
        EmailCheckStatus.UNDELIVERABLE,
        EmailCheckStatus.CATCH_ALL,
        EmailCheckStatus.UNKNOWN,
        EmailCheckStatus.TEMPORARY_ERROR,
    }
)


@dataclass(slots=True)
class PaidRun:
    """Estado de uma execução de `handle`."""

    counters: Counter[str] = field(default_factory=Counter)
    catch_all_domains: set[str] = field(default_factory=set)


async def verify_value(deps: Deps, ctx: StepContext, value: ContactValue, run: PaidRun) -> None:
    raise NotImplementedError("T6: verify_value")
