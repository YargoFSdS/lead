"""Etapa VALIDATE_PAID (spec 06, §5.4). Esqueleto da T6-08."""

from app.core.logging import get_logger
from app.domain.deps import Deps
from app.domain.enums import ContactType, Step, StepOutcome
from app.domain.models import StepContext, StepResult
from app.domain.ports import StepHandler
from app.repositories.contacts import get_contact_checks, list_contacts_for_validation
from app.services.email_validation.free_checks import collect_values, is_paid_eligible
from app.services.email_validation.paid import PaidRun, verify_value

_log = get_logger(__name__)


class ValidatePaidHandler:
    step: Step = Step.VALIDATE_PAID

    def __init__(self, deps: Deps) -> None:
        self._deps = deps

    async def handle(self, ctx: StepContext) -> StepResult:
        deps = self._deps
        if not ctx.options.email_verification_enabled:
            self._log_final(ctx, {})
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
            self._log_final(ctx, {})
            return StepResult(outcome=StepOutcome.SKIPPED, next_step=None)

        run = PaidRun()
        for value in eligible:
            await verify_value(deps, ctx, value, run)
        self._log_final(ctx, dict(run.counters))
        return StepResult(outcome=StepOutcome.DONE, next_step=None, counters=dict(run.counters))

    @staticmethod
    def _log_final(ctx: StepContext, counters: dict[str, int]) -> None:
        _log.info(
            "t6.paid.done",
            extra={
                "job_id": str(ctx.job_id),
                "company_id": str(ctx.company_id),
                "counters": counters,
            },
        )


def build_handler(deps: Deps) -> StepHandler:
    return ValidatePaidHandler(deps)
