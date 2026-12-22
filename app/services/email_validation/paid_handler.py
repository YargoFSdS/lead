"""Etapa VALIDATE_PAID (spec 06, §5.4). Esqueleto da T6-08.

`build_handler` segue no stub até a T6-23 (P2).
"""

from app.domain.deps import Deps
from app.domain.enums import ContactType, Step, StepOutcome
from app.domain.models import StepContext, StepResult
from app.domain.ports import StepHandler
from app.repositories.contacts import get_contact_checks, list_contacts_for_validation
from app.services._stub import PassThroughHandler
from app.services.email_validation.free_checks import collect_values, is_paid_eligible
from app.services.email_validation.paid import PaidRun, verify_value


class ValidatePaidHandler:
    step: Step = Step.VALIDATE_PAID

    def __init__(self, deps: Deps) -> None:
        self._deps = deps

    async def handle(self, ctx: StepContext) -> StepResult:
        deps = self._deps
        if not ctx.options.email_verification_enabled:
            return StepResult(outcome=StepOutcome.SKIPPED, next_step=None)

        async with deps.session_factory() as session, session.begin():
            contacts = await list_contacts_for_validation(session, ctx.company_id)
            emails = [
                v
                for v in collect_values(contacts, deps.settings.pepper)
                if v.type == ContactType.EMAIL
            ]
            checks = await get_contact_checks(
                session, [(ContactType.EMAIL, v.value_hash) for v in emails]
            )
        now = deps.clock.now()
        eligible = [
            v
            for v in emails
            if is_paid_eligible(checks.get((ContactType.EMAIL, v.value_hash)), now)
        ]
        if not eligible:
            return StepResult(outcome=StepOutcome.SKIPPED, next_step=None)

        run = PaidRun()
        for value in eligible:
            await verify_value(deps, ctx, value, run)
        return StepResult(outcome=StepOutcome.DONE, next_step=None, counters=dict(run.counters))


def build_handler(deps: Deps) -> StepHandler:
    return PassThroughHandler(Step.VALIDATE_PAID)
