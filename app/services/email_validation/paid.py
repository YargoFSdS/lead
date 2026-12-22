"""Núcleo por valor da etapa VALIDATE_PAID (spec 06, §5.4 e §6, R11 a R17). Esqueleto da T6-08."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from app.core.errors import PermanentError
from app.domain.constants import OPERATION_VERIFY
from app.domain.deps import Deps
from app.domain.enums import ContactType, EmailCheckStatus
from app.domain.models import StepContext
from app.repositories.contacts import get_contact_checks, upsert_contact_check
from app.repositories.types import ContactCheckUpsert
from app.services.email_validation.free_checks import email_check_expiry, is_paid_eligible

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
    """R11 a R16 para um e-mail: exclusão por valor, releitura, supressão, cobrança e gravação."""
    key = (ContactType.EMAIL, value.value_hash)
    async with deps.rate_limits.exclusive(f"verify:EMAIL:{value.value_hash}"):
        now = deps.clock.now()
        async with deps.session_factory() as session, session.begin():
            check = (await get_contact_checks(session, [key])).get(key)
        if not is_paid_eligible(check, now):
            return
        if await deps.suppression.is_suppressed(ContactType.EMAIL, value.normalized_value):
            run.counters["email.suppressed_skipped"] += 1
            return

        name = deps.email_verifier.name
        async with deps.budget.charge(
            job_id=ctx.job_id, provider=name, operation=OPERATION_VERIFY, units=1
        ):
            async with deps.rate_limits.provider(name):
                result = await deps.email_verifier.verify(value.normalized_value)
            if result.status not in PROVIDER_STATES:
                raise PermanentError("bad verifier result", error_code="EMAIL_VERIFIER_BAD_RESULT")

        metadata: dict[str, str | int | float | bool] = {"stage": "provider"}
        reason = result.metadata_minimized.get("reason")
        if reason is not None:
            metadata["reason"] = reason
        data = ContactCheckUpsert(
            type=ContactType.EMAIL,
            normalized_value=value.normalized_value,
            status=result.status,
            provider=result.provider,
            expires_at=email_check_expiry(
                result.status, deps.clock.now(), deps.settings.email_check_ttl_days
            ),
            metadata_minimized=metadata,
        )
        async with deps.session_factory() as session, session.begin():
            written = await upsert_contact_check(
                session, data, pepper=deps.settings.pepper, now=deps.clock.now()
            )
        if written:
            run.counters[f"email.status.{result.status.value.lower()}"] += 1
