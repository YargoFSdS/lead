"""Catálogo fechado de contadores do job (spec 00 §5.3.1 e §10; R28)."""

from collections.abc import Mapping

from app.domain.enums import Department, DomainSource, EmailCheckStatus, PhoneCheckStatus

COUNTER_MAX_VALUE = 2**31 - 1  # teto por soma, para caber no parâmetro inteiro do banco
COUNTER_KEY_PATTERN = r"^[a-z0-9_]+(\.[a-z0-9_]+)+$"

_LITERAL_KEYS = (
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
)

COUNTER_KEYS: frozenset[str] = frozenset(
    (
        *_LITERAL_KEYS,
        *(f"domain.confirmed.{m.value.lower()}" for m in DomainSource),
        *(f"contacts.department.{m.value.lower()}" for m in Department),
        *(f"email.status.{m.value.lower()}" for m in EmailCheckStatus),
        *(f"phone.status.{m.value.lower()}" for m in PhoneCheckStatus),
    )
)


def is_counter_key(key: str) -> bool:
    return key in COUNTER_KEYS


def validate_counters(counters: Mapping[str, int]) -> None:
    """Levanta ValueError na primeira violação (chave fora do catálogo ou valor inválido)."""
    for key, value in counters.items():
        if key not in COUNTER_KEYS:
            raise ValueError(f"unknown counter key: {key}")
        if type(value) is not int or not 0 <= value <= COUNTER_MAX_VALUE:
            raise ValueError(f"invalid counter value: {key}")
