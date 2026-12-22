"""Etapa VALIDATE_FREE (spec 06, §5.4 e §6). Passos 1 a 4, com os ramos de e-mail e telefone.

`build_handler` segue no stub até a T6-23 (P2).
"""

from collections import Counter
from datetime import datetime

import phonenumbers

from app.core.errors import RetryableError
from app.core.logging import get_logger
from app.domain.constants import PROVIDER_LOCAL
from app.domain.deps import Deps
from app.domain.enums import ContactType, EmailCheckStatus, MxStatus, Step, StepOutcome
from app.domain.models import StepContext, StepResult
from app.domain.ports import StepHandler
from app.repositories.contacts import (
    get_contact_checks,
    list_contacts_for_validation,
    upsert_contact_check,
)
from app.repositories.types import ContactCheckUpsert
from app.services._stub import PassThroughHandler
from app.services.email_validation.free_checks import (
    ContactValue,
    FreeDecision,
    collect_values,
    decide_free_status,
    email_check_expiry,
    is_fresh,
    resolve_domain_mx,
)
from app.services.email_validation.syntax import EmailSyntax
from app.services.phone_validation.validator import validate_phone

_log = get_logger(__name__)


async def _decide_email(deps: Deps, value: ContactValue, memo: dict[str, MxStatus]) -> FreeDecision:
    """R7 a R10: decisão da fase gratuita para um e-mail (consulta MX só se a sintaxe é válida)."""
    if not value.syntax_valid or value.ascii_domain is None:
        return decide_free_status(EmailSyntax(valid=False, ascii_domain=None), None)
    mx = await resolve_domain_mx(deps, value.ascii_domain, memo)
    return decide_free_status(EmailSyntax(valid=True, ascii_domain=value.ascii_domain), mx)


async def _grava_email(
    deps: Deps, value: ContactValue, decision: FreeDecision, now: datetime
) -> bool:
    """R11: grava a verificação do e-mail; `False` se a gravação foi recusada (R12, supressão)."""
    metadata: dict[str, str | int | float | bool] = {"stage": decision.stage}
    if decision.reason is not None:
        metadata["reason"] = decision.reason
    async with deps.session_factory() as session, session.begin():
        return await upsert_contact_check(
            session,
            ContactCheckUpsert(
                type=ContactType.EMAIL,
                normalized_value=value.normalized_value,
                status=decision.status,
                provider=PROVIDER_LOCAL,
                expires_at=email_check_expiry(
                    decision.status, now, deps.settings.email_check_ttl_days
                ),
                metadata_minimized=metadata,
            ),
            pepper=deps.settings.pepper,
            now=now,
        )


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
        dns_temporary = False
        memo: dict[str, MxStatus] = {}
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
                decision = await _decide_email(deps, value, memo)
                if decision.status == EmailCheckStatus.TEMPORARY_ERROR:
                    dns_temporary = True
                if await _grava_email(deps, value, decision, now):
                    counters[f"email.status.{decision.status.value.lower()}"] += 1
                    written += 1
                continue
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
        if dns_temporary:
            # passo 4 (spec 06 §6): só depois de gravar os demais valores
            raise RetryableError("dns temporary error", error_code="DNS_TEMPORARY_ERROR")
        outcome = StepOutcome.DONE if written else StepOutcome.SKIPPED
        return StepResult(outcome=outcome, next_step=Step.VALIDATE_PAID, counters=result_counters)


def build_handler(deps: Deps) -> StepHandler:
    return PassThroughHandler(Step.VALIDATE_FREE)
