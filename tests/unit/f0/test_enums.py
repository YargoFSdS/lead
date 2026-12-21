"""Enums e constantes do domínio (spec 00 §5.2, §5.3)."""

import enum

from app.domain import constants, enums
from app.domain.constants import (
    JOB_ITEM_LEASE_SECONDS,
    PAID_STEPS,
    STEP_ORDER,
    STEP_PRIORITY,
    STEP_TIMEOUT_SECONDS,
    TERMINAL_ITEM_STATUSES,
    TERMINAL_JOB_STATUSES,
)
from app.domain.enums import (
    ContactOrigin,
    Department,
    EmailCheckStatus,
    JobItemStatus,
    JobStatus,
    PhoneCheckStatus,
    Step,
)

ALL_ENUMS = [
    c
    for c in vars(enums).values()
    if isinstance(c, type)
    and issubclass(c, enum.StrEnum)
    and c is not enum.StrEnum
    and c.__module__ == enums.__name__
]


def names(e: type[enum.StrEnum]) -> list[str]:
    return [m.name for m in e]


def test_all_enums_are_strenum_with_name_equal_value() -> None:
    assert len(ALL_ENUMS) == 30
    for e in ALL_ENUMS:
        assert all(m.name == m.value for m in e), e.__name__


def test_step_order_matches_enum_declaration() -> None:
    assert tuple(Step) == STEP_ORDER
    assert [STEP_PRIORITY[s] for s in STEP_ORDER] == [0, 1, 2, 3, 4, 5]


def test_department_has_the_twelve_readme_codes() -> None:
    assert names(Department) == [
        "HUMAN_RESOURCES", "TECHNOLOGY", "FINANCE", "TAX", "ACCOUNTING", "SALES",
        "PROCUREMENT", "LEGAL", "ADMIN", "CUSTOMER_SERVICE", "GENERAL", "UNKNOWN",
    ]  # fmt: skip


def test_job_status_has_the_seven_readme_states() -> None:
    assert names(JobStatus) == [
        "QUEUED", "RUNNING", "PAUSED_BUDGET", "COMPLETED", "COMPLETED_WITH_ERRORS",
        "FAILED", "CANCELLED",
    ]  # fmt: skip


def test_check_status_enums_have_expected_members() -> None:
    assert names(EmailCheckStatus) == [
        "NOT_CHECKED", "SYNTAX_INVALID", "DOMAIN_INVALID", "DELIVERABLE", "UNDELIVERABLE",
        "CATCH_ALL", "UNKNOWN", "TEMPORARY_ERROR",
    ]  # fmt: skip
    assert names(PhoneCheckStatus) == ["INVALID", "FORMAT_VALID", "UNKNOWN"]


def test_contact_origin_members() -> None:
    assert names(ContactOrigin) == ["IMPORT", "SITE", "REGISTRY"]


def test_other_enums_follow_spec_table() -> None:
    assert names(enums.JobItemStatus) == [
        "PENDING", "RUNNING", "DONE", "SKIPPED", "FAILED", "WAITING_BUDGET", "CANCELLED",
    ]  # fmt: skip
    assert names(enums.DomainSource) == [
        "INFORMED", "IMPORT_EMAIL", "REGISTRY_EMAIL", "GROUP", "HEURISTIC", "SEARCH",
    ]  # fmt: skip
    assert names(enums.IdentityBasis) == [
        "CNPJ_EXACT", "HUMAN_REVIEW", "IMPORTED", "CNPJ_ROOT", "TWO_SIGNALS",
        "LLM_CORROBORATED", "NONE",
    ]  # fmt: skip
    assert names(enums.FetchStatus)[-2:] == ["TIMEOUT", "NETWORK_ERROR"]
    assert not hasattr(enums, "HostStatus")
    assert not hasattr(enums.RegistryStatus, "UNKNOWN")


def test_step_timeout_is_below_lease() -> None:
    assert STEP_TIMEOUT_SECONDS < JOB_ITEM_LEASE_SECONDS
    assert (STEP_TIMEOUT_SECONDS, JOB_ITEM_LEASE_SECONDS) == (330, 420)


def test_paid_steps() -> None:
    assert {Step.DOMAIN_PAID, Step.VALIDATE_PAID} == PAID_STEPS


def test_terminal_statuses() -> None:
    assert JobStatus.PAUSED_BUDGET not in TERMINAL_JOB_STATUSES
    assert JobStatus.RUNNING not in TERMINAL_JOB_STATUSES
    assert JobItemStatus.PENDING not in TERMINAL_ITEM_STATUSES
    assert JobItemStatus.WAITING_BUDGET in TERMINAL_ITEM_STATUSES


def test_authority_strength_and_limits() -> None:
    c = constants
    assert c.DECIDED_BY_AUTHORITY[None] == 0
    assert c.DECIDED_BY_AUTHORITY[enums.DecidedBy.HUMAN] == 3
    assert c.DOMAIN_SOURCE_STRENGTH[enums.DomainSource.INFORMED] == 6
    assert c.PROVIDER_LIMITS["brave"] == c.ProviderLimit(1.0, 1, 1)
    assert c.ProviderLimit(1.0, 1, 1) == c.DEFAULT_PROVIDER_LIMIT
    assert {"search", "match", "verify"} == c.OPERATIONS
    assert c.EVIDENCE_EXCERPT_MAX_CHARS == 300
