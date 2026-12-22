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


SPEC_ENUMS: dict[str, list[str]] = {
    "Step": [
        "REGISTRY",
        "DOMAIN_FREE",
        "DOMAIN_PAID",
        "CONTACTS",
        "VALIDATE_FREE",
        "VALIDATE_PAID",
    ],
    "JobStatus": [
        "QUEUED",
        "RUNNING",
        "PAUSED_BUDGET",
        "COMPLETED",
        "COMPLETED_WITH_ERRORS",
        "FAILED",
        "CANCELLED",
    ],
    "JobItemStatus": [
        "PENDING",
        "RUNNING",
        "DONE",
        "SKIPPED",
        "FAILED",
        "WAITING_BUDGET",
        "CANCELLED",
    ],
    "StepOutcome": ["DONE", "SKIPPED"],
    "ImportKind": ["COMPANIES", "REVIEW_DECISIONS"],
    "ImportStatus": ["PROCESSING", "COMPLETED", "FAILED"],
    "Eligibility": ["PENDING", "ELIGIBLE", "INELIGIBLE", "NOT_IN_REGISTRY"],
    "RegistryStatus": ["ACTIVE", "SUSPENDED", "UNFIT", "CLOSED", "VOID"],
    "EmailDomainKind": ["CORPORATE", "FREE_PROVIDER", "SHARED"],
    "CompanyDomainState": [
        "PENDING",
        "FREE_EXHAUSTED",
        "CONFIRMED",
        "REVIEW_REQUIRED",
        "NOT_FOUND",
    ],
    "DomainLinkStatus": ["CANDIDATE", "CONFIRMED", "REJECTED", "REVIEW_REQUIRED"],
    "DomainLinkKind": ["WEBSITE", "EMAIL"],
    "DomainSource": ["INFORMED", "IMPORT_EMAIL", "REGISTRY_EMAIL", "GROUP", "HEURISTIC", "SEARCH"],
    "DecidedBy": ["LLM", "RULE", "HUMAN"],
    "DnsStatus": ["NOT_CHECKED", "RESOLVES", "NXDOMAIN", "NO_ADDRESS", "TEMPORARY_ERROR"],
    "MxStatus": ["NOT_CHECKED", "HAS_MX", "IMPLICIT_MX", "NULL_MX", "NO_MX", "TEMPORARY_ERROR"],
    "SharedReason": ["REGISTRY_ROOT_COUNT", "LINK_ROOT_COUNT", "MANUAL"],
    "EvidenceSourceType": ["PAGE_TEXT", "MAILTO", "TEL", "STRUCTURED_DATA"],
    "EvidenceKind": [
        "CNPJ_EXACT",
        "CNPJ_SAME_ROOT",
        "CNPJ_OTHER_ROOT",
        "NAME_MATCH",
        "CITY_STATE",
        "ADDRESS",
        "AREA_CODE",
        "CONTACT_PUBLISHED",
    ],
    "ContactType": ["EMAIL", "PHONE"],
    "ContactOrigin": ["IMPORT", "SITE", "REGISTRY"],
    "Department": [
        "HUMAN_RESOURCES",
        "TECHNOLOGY",
        "FINANCE",
        "TAX",
        "ACCOUNTING",
        "SALES",
        "PROCUREMENT",
        "LEGAL",
        "ADMIN",
        "CUSTOMER_SERVICE",
        "GENERAL",
        "UNKNOWN",
    ],
    "EmailCheckStatus": [
        "NOT_CHECKED",
        "SYNTAX_INVALID",
        "DOMAIN_INVALID",
        "DELIVERABLE",
        "UNDELIVERABLE",
        "CATCH_ALL",
        "UNKNOWN",
        "TEMPORARY_ERROR",
    ],
    "PhoneCheckStatus": ["INVALID", "FORMAT_VALID", "UNKNOWN"],
    "PhoneLineType": ["FIXED", "MOBILE", "TOLL_FREE", "UNKNOWN"],
    "SuppressionReason": ["OPPOSITION", "BLOCK"],
    "MatchDecision": ["CONFIRMED", "REVIEW_REQUIRED", "REJECTED"],
    "FetchStatus": [
        "OK",
        "HTTP_ERROR",
        "BLOCKED_ROBOTS",
        "BLOCKED_SSRF",
        "TOO_LARGE",
        "UNSUPPORTED_MIME",
        "TOO_MANY_REDIRECTS",
        "TIMEOUT",
        "NETWORK_ERROR",
    ],
    "PageKind": ["HOME", "CONTACT", "ABOUT", "CAREERS", "SUPPORT", "PRIVACY", "OTHER"],
    "IdentityBasis": [
        "CNPJ_EXACT",
        "HUMAN_REVIEW",
        "IMPORTED",
        "CNPJ_ROOT",
        "TWO_SIGNALS",
        "LLM_CORROBORATED",
        "NONE",
    ],
}

# §5.2: valores e nomes que não existem
FORBIDDEN: dict[str, list[str]] = {
    "RegistryStatus": ["UNKNOWN"],
    "EmailDomainKind": ["NONE"],
    "Eligibility": ["INACTIVE", "ACTIVE"],
    "StepOutcome": ["FAILED_RETRYABLE", "FAILED_PERMANENT", "WAITING_BUDGET"],
    "DnsStatus": ["RESOLVED"],
    "EvidenceKind": ["LOCALITY", "DDD", "CONTACT"],
    "EvidenceSourceType": ["SITE_PAGE", "JSON_LD", "TEXT", "IMPORT"],
    "SharedReason": ["ROOT_THRESHOLD"],
}
FORBIDDEN_ENUMS = [
    "HostStatus", "CompanyEligibility", "DomainLinkSource", "DomainKind", "DomainState",
    "LineType", "ContactSourceKind",
]  # fmt: skip


def names(e: type[enum.StrEnum]) -> list[str]:
    return [m.name for m in e]


def test_all_enums_are_strenum_with_name_equal_value() -> None:
    assert len(ALL_ENUMS) == 30
    for e in ALL_ENUMS:
        assert all(m.name == m.value for m in e), e.__name__


def test_every_enum_members_match_spec_table() -> None:
    assert {e.__name__ for e in ALL_ENUMS} == set(SPEC_ENUMS)
    for e in ALL_ENUMS:
        assert names(e) == SPEC_ENUMS[e.__name__], e.__name__


def test_forbidden_names_do_not_exist() -> None:
    for enum_name, members in FORBIDDEN.items():
        for member in members:
            assert not hasattr(getattr(enums, enum_name), member), (enum_name, member)
    for name in FORBIDDEN_ENUMS:
        assert not hasattr(enums, name), name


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
