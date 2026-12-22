"""Catálogo fechado de contadores (spec 00 §5.3.1, §10; R28)."""

import re

import pytest

from app.domain.counters import (
    COUNTER_KEY_PATTERN,
    COUNTER_KEYS,
    is_counter_key,
    validate_counters,
)

# §10: 32 chaves literais + famílias (6 + 12 + 8 + 3 = 29)
LITERAL_KEYS = {
    "worker.companies_seeded",
    "worker.retries",
    "worker.rate_limited",
    "worker.timeouts",
    "worker.budget_denied",
    "worker.lease_lost",
    "worker.job_errors",
    "registry.active",
    "registry.inactive",
    "registry.not_found",
    "registry.contacts_email",
    "registry.contacts_phone",
    "domain.review_required",
    "domain.not_found",
    "domain.free_exhausted",
    "domain.shared",
    "domain.blocklisted",
    "domain.heuristic_dns_miss",
    "search.requests",
    "matcher.requests",
    "matcher.invalid_responses",
    "crawl.domains",
    "crawl.pages",
    "crawl.needs_js",
    "crawl.robots_blocked",
    "crawl.fetch_errors",
    "contacts.found",
    "contacts.personal",
    "contacts.deobfuscated",
    "contacts.suppressed",
    "email.suppressed_skipped",
    "email.catch_all_cached",
}
FAMILIES = {
    "domain.confirmed.": [
        "informed",
        "import_email",
        "registry_email",
        "group",
        "heuristic",
        "search",
    ],
    "contacts.department.": [
        "human_resources",
        "technology",
        "finance",
        "tax",
        "accounting",
        "sales",
        "procurement",
        "legal",
        "admin",
        "customer_service",
        "general",
        "unknown",
    ],
    "email.status.": [
        "not_checked",
        "syntax_invalid",
        "domain_invalid",
        "deliverable",
        "undeliverable",
        "catch_all",
        "unknown",
        "temporary_error",
    ],
    "phone.status.": ["invalid", "format_valid", "unknown"],
}


def test_catalog_is_exactly_the_spec_table() -> None:
    expected = LITERAL_KEYS | {p + m for p, ms in FAMILIES.items() for m in ms}
    assert len(LITERAL_KEYS) == 32
    assert len(COUNTER_KEYS) == 61
    assert set(COUNTER_KEYS) == expected


def test_every_key_matches_pattern() -> None:
    assert all(re.match(COUNTER_KEY_PATTERN, k) for k in COUNTER_KEYS)


@pytest.mark.parametrize(
    "key",
    [
        "domain.confirmed.search",
        "domain.confirmed.import_email",
        "contacts.department.unknown",
        "email.status.catch_all",
        "phone.status.format_valid",
        "contacts.personal",
        "contacts.deobfuscated",
        "registry.contacts_email",
        "registry.contacts_phone",
    ],
)
def test_catalog_contains(key: str) -> None:
    assert is_counter_key(key)
    validate_counters({key: 1})


def test_family_sizes() -> None:
    assert len([k for k in COUNTER_KEYS if k.startswith("contacts.department.")]) == 12
    assert len([k for k in COUNTER_KEYS if k.startswith("email.status.")]) == 8
    assert len([k for k in COUNTER_KEYS if k.startswith("phone.status.")]) == 3
    assert len([k for k in COUNTER_KEYS if k.startswith("domain.confirmed.")]) == 6


def test_empty_and_known_ok() -> None:
    validate_counters({})
    validate_counters({"registry.active": 1})


@pytest.mark.parametrize(
    "key",
    [
        "registry_active",
        "t6.email.DELIVERABLE",
        "items.REGISTRY.DONE",
        "contacts.personal_discarded",
        "contacts.obfuscated_skipped",
    ],
)
def test_unknown_key(key: str) -> None:
    assert not is_counter_key(key)
    with pytest.raises(ValueError, match=f"unknown counter key: {re.escape(key)}"):
        validate_counters({key: 1})


@pytest.mark.parametrize("value", [-1, True])
def test_invalid_value(value: int) -> None:
    with pytest.raises(ValueError, match=r"invalid counter value: registry\.active"):
        validate_counters({"registry.active": value})
