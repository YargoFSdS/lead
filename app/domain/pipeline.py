"""Encadeamento do pipeline (spec 00, §5.5; R22)."""

from app.domain.enums import Step
from app.domain.models import JobOptions

FIRST_STEP: Step = Step.REGISTRY

DEFAULT_NEXT: dict[Step, Step | None] = {
    Step.REGISTRY: Step.DOMAIN_FREE,
    Step.DOMAIN_FREE: Step.DOMAIN_PAID,
    Step.DOMAIN_PAID: Step.CONTACTS,
    Step.CONTACTS: Step.VALIDATE_FREE,
    Step.VALIDATE_FREE: Step.VALIDATE_PAID,
    Step.VALIDATE_PAID: None,
}


def step_allowed(step: Step, options: JobOptions) -> bool:
    if step is Step.DOMAIN_PAID:
        return options.search_enabled or options.llm_enabled
    if step is Step.VALIDATE_PAID:
        return options.email_verification_enabled
    return True


def resolve_next_step(proposed: Step | None, options: JobOptions) -> Step | None:
    if proposed is None:
        return None
    if step_allowed(proposed, options):
        return proposed
    if proposed is Step.DOMAIN_PAID:
        return Step.VALIDATE_FREE
    return None
