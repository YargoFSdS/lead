"""Constantes da T3 (spec 03, §6.0). Mudar qualquer limiar muda RULE_VERSION (R53)."""

from app.domain.enums import DomainSource

RULE_VERSION = "t3-rules-1"
HEURISTIC_TLDS: tuple[str, ...] = (".com.br", ".com")
MIN_LABEL_CHARS = 4
IDENTITY_MAX_PAGES = 4  # e nunca mais que settings.max_pages_per_domain
NAME_MATCH_THRESHOLD = 0.85
CORE_PHRASE_SCORE = 0.90
MIN_NAME_KEY_CHARS = 5
MAX_DISTINCT_ROOTS_ON_SITE = 3
EXCERPT_MAX_CHARS = 200
NAME_EXCERPT_MAX_CHARS = 120
SEARCH_RESULT_LIMIT = 10
SEARCH_MAX_CANDIDATES = 5
MATCHER_MAX_CANDIDATES = 3
MATCHER_MAX_EVIDENCE = 8
LLM_MAX_OUTPUT_TOKENS = 600
LLM_TIMEOUT_SECONDS = 30
BRAVE_TIMEOUT_SECONDS = 10
STEP_TIME_BUDGET_SECONDS = 190  # fora de RULES_FINGERPRINT (R56)

STRONG_SOURCES: frozenset[DomainSource] = frozenset(
    {DomainSource.INFORMED, DomainSource.IMPORT_EMAIL, DomainSource.REGISTRY_EMAIL}
)

RULES_FINGERPRINT = ""  # valor registrado na T3-48


def rules_fingerprint() -> str:
    raise NotImplementedError("T3: rules_fingerprint")
