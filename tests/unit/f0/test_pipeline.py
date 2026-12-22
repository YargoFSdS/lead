"""Encadeamento do pipeline (spec 00, §5.5; R22)."""

from itertools import product

import pytest

from app.domain.enums import Step
from app.domain.models import JobOptions
from app.domain.pipeline import DEFAULT_NEXT, FIRST_STEP, resolve_next_step, step_allowed

OPTIONS = [
    JobOptions(search_enabled=s, llm_enabled=m, email_verification_enabled=e)
    for s, m, e in product([False, True], repeat=3)
]


def test_default_next_covers_every_step() -> None:
    assert DEFAULT_NEXT == {
        Step.REGISTRY: Step.DOMAIN_FREE,
        Step.DOMAIN_FREE: Step.DOMAIN_PAID,
        Step.DOMAIN_PAID: Step.CONTACTS,
        Step.CONTACTS: Step.VALIDATE_FREE,
        Step.VALIDATE_FREE: Step.VALIDATE_PAID,
        Step.VALIDATE_PAID: None,
    }
    assert FIRST_STEP is Step.REGISTRY


@pytest.mark.parametrize("options", OPTIONS)
def test_step_allowed_table(options: JobOptions) -> None:
    assert step_allowed(Step.DOMAIN_PAID, options) == (
        options.search_enabled or options.llm_enabled
    )
    assert step_allowed(Step.VALIDATE_PAID, options) == options.email_verification_enabled
    for step in (Step.REGISTRY, Step.DOMAIN_FREE, Step.CONTACTS, Step.VALIDATE_FREE):
        assert step_allowed(step, options) is True


@pytest.mark.parametrize("options", OPTIONS)
@pytest.mark.parametrize("proposed", [*Step, None])
def test_resolve_next_step_table(proposed: Step | None, options: JobOptions) -> None:
    result = resolve_next_step(proposed, options)
    if proposed is None:
        assert result is None
    elif step_allowed(proposed, options):
        assert result is proposed
    elif proposed is Step.DOMAIN_PAID:
        assert result is Step.VALIDATE_FREE
    else:
        assert proposed is Step.VALIDATE_PAID
        assert result is None
