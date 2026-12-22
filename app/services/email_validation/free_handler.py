"""Etapa VALIDATE_FREE (spec 06, §5.4 e §6). Passos 1 a 4; o ramo de e-mail é da T6-14.

`build_handler` segue no stub até a T6-23 (P2).
"""

from collections import Counter

import phonenumbers

from app.core.logging import get_logger
from app.domain.constants import PROVIDER_LOCAL
from app.domain.deps import Deps
from app.domain.enums import ContactType, Step, StepOutcome
from app.domain.models import StepContext, StepResult
from app.domain.ports import StepHandler
from app.repositories.contacts import (
    get_contact_checks,
    list_contacts_for_validation,
    upsert_contact_check,
)
from app.repositories.types import ContactCheckUpsert
from app.services._stub import PassThroughHandler
from app.services.email_validation.free_checks import collect_values, is_fresh
from app.services.phone_validation.validator import validate_phone

_log = get_logger(__name__)


class ValidateFreeHandler:
    step: Step = Step.VALIDATE_FREE

    def __init__(self, deps: Deps) -> None:
        self._deps = deps

    async def handle(self, ctx: StepContext) -> StepResult:
        deps = self._deps
        now = deps.clock.now()
        async with deps.session_factory() as session:
            contacts = await list_contacts_for_validation(session, ctx.company_id)
            values = collect_values(contacts, deps.settings.pepper)
            checks = await get_contact_checks(session, [(v.type, v.value_hash) for v in values])

        counters: Counter[str] = Counter()
        phones_suppressed = 0
        written = 0
        for value in values:
            if is_fresh(checks.get((value.type, value.value_hash)), now):
                continue
            if await deps.suppression.is_suppressed(value.type, value.normalized_value):
                if value.type == ContactType.EMAIL:
                    counters["email.suppressed_skipped"] += 1
                else:
                    phones_suppressed += 1
                continue
            if value.type == ContactType.EMAIL:
                raise NotImplementedError("T6: ValidateFreeHandler e-mail")
            phone = validate_phone(value.normalized_value)
            async with deps.session_factory() as session, session.begin():
                stored = await upsert_contact_check(
                    session,
                    ContactCheckUpsert(
                        type=ContactType.PHONE,
                        normalized_value=value.normalized_value,
                        status=phone.status,
                        provider=PROVIDER_LOCAL,
                        line_type=phone.line_type,
                        expires_at=None,
                        metadata_minimized={"stage": "format", "lib": phonenumbers.__version__},
                    ),
                    pepper=deps.settings.pepper,
                    now=now,
                )
            if stored:
                counters[f"phone.status.{phone.status.value.lower()}"] += 1
                written += 1

        result_counters = {key: count for key, count in counters.items() if count}
        _log.info(
            "t6.free.done",
            extra={
                "job_id": str(ctx.job_id),
                "company_id": str(ctx.company_id),
                "counters": result_counters,
                "phones_suppressed": phones_suppressed,
            },
        )
        outcome = StepOutcome.DONE if written else StepOutcome.SKIPPED
        return StepResult(outcome=outcome, next_step=Step.VALIDATE_PAID, counters=result_counters)


def build_handler(deps: Deps) -> StepHandler:
    return PassThroughHandler(Step.VALIDATE_FREE)
