"""Catálogo fechado de contadores (spec 00 §5.3.1, §10; R28)."""

import re

import pytest

from app.domain.counters import (
    COUNTER_KEY_PATTERN,
    COUNTER_KEYS,
    is_counter_key,
    validate_counters,
)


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
