"""Constantes do domínio (spec 00 §5.3)."""

from typing import NamedTuple

from app.domain.enums import DecidedBy, DomainSource, JobItemStatus, JobStatus, Step

RULE_VERSION_UNSET = "unset"
EVIDENCE_EXCERPT_MAX_CHARS = 300
REJECTED_REPORT_MAX_ENTRIES = 10_000
REVIEW_MAX_ROWS = 50_000  # linhas de dados do CSV de decisões (uma transação)

# worker (T7). São constantes, não variáveis de ambiente: nenhuma entra no .env.example.
JOB_ITEM_LEASE_SECONDS = 420  # prazo de posse de um item reservado
STEP_TIMEOUT_SECONDS = 330  # teto do handler; DEVE ser < JOB_ITEM_LEASE_SECONDS
JOB_ITEM_MAX_ATTEMPTS = 3  # README §11
SEED_PAGE_SIZE = 500  # README §11 (500 a 1.000)
RETRY_BASE_SECONDS = 2.0
RETRY_MAX_SECONDS = 300.0
RETRY_AFTER_MAX_SECONDS = 3600.0  # teto para Retry-After informado por terceiros
WORKER_IDLE_SLEEP_SECONDS = 1.0
SHUTDOWN_GRACE_SECONDS = 30.0
RATE_LIMIT_MAX_HOSTS = 10_000

# DNS e verificador (T6)
DNS_TIMEOUT_SECONDS = 3.0  # por consulta
DNS_LIFETIME_SECONDS = 6.0  # total, com as tentativas
MILLIONVERIFIER_TIMEOUT_SECONDS = 20.0

# API (T8)
MAX_UPLOAD_BYTES = 10_485_760  # 10 MiB
MAX_JSON_BODY_BYTES = 65_536
EXPORT_PAGE_SIZE = 500


class ProviderLimit(NamedTuple):
    rate_per_second: float
    burst: int
    max_concurrency: int


DEFAULT_PROVIDER_LIMIT = ProviderLimit(1.0, 1, 1)
PROVIDER_LIMITS: dict[str, ProviderLimit] = {  # chave = atributo name do provedor
    "fake": ProviderLimit(1000.0, 1000, 100),
    "brave": ProviderLimit(1.0, 1, 1),
    "openai": ProviderLimit(2.0, 2, 2),
    "millionverifier": ProviderLimit(5.0, 5, 5),
}

STEP_ORDER: tuple[Step, ...] = (
    Step.REGISTRY,
    Step.DOMAIN_FREE,
    Step.DOMAIN_PAID,
    Step.CONTACTS,
    Step.VALIDATE_FREE,
    Step.VALIDATE_PAID,
)
STEP_PRIORITY: dict[Step, int] = {s: i for i, s in enumerate(STEP_ORDER)}  # 0..5; maior roda antes
PAID_STEPS: frozenset[Step] = frozenset({Step.DOMAIN_PAID, Step.VALIDATE_PAID})

TERMINAL_ITEM_STATUSES: frozenset[JobItemStatus] = frozenset(
    {
        JobItemStatus.DONE,
        JobItemStatus.SKIPPED,
        JobItemStatus.FAILED,
        JobItemStatus.WAITING_BUDGET,
        JobItemStatus.CANCELLED,
    }
)
TERMINAL_JOB_STATUSES: frozenset[JobStatus] = frozenset(
    {
        JobStatus.COMPLETED,
        JobStatus.COMPLETED_WITH_ERRORS,
        JobStatus.FAILED,
        JobStatus.CANCELLED,
    }
)

DECIDED_BY_AUTHORITY: dict[DecidedBy | None, int] = {
    None: 0,
    DecidedBy.LLM: 1,
    DecidedBy.RULE: 2,
    DecidedBy.HUMAN: 3,
}
DOMAIN_SOURCE_STRENGTH: dict[DomainSource, int] = {
    DomainSource.INFORMED: 6,
    DomainSource.IMPORT_EMAIL: 5,
    DomainSource.REGISTRY_EMAIL: 4,
    DomainSource.GROUP: 3,
    DomainSource.HEURISTIC: 2,
    DomainSource.SEARCH: 1,
}

OPERATION_SEARCH = "search"
OPERATION_MATCH = "match"
OPERATION_VERIFY = "verify"
OPERATIONS: frozenset[str] = frozenset({OPERATION_SEARCH, OPERATION_MATCH, OPERATION_VERIFY})
PROVIDER_LOCAL = "local"  # contact_checks.provider das validações gratuitas
