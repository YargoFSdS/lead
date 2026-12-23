"""Constantes da T3 (spec 03, §6.0). Mudar qualquer limiar muda RULE_VERSION (R53)."""

import json
from datetime import UTC, datetime
from typing import Final

from app.domain.enums import DomainSource

RULE_VERSION = "t3-rules-4"
# Instante (UTC) em que o RULE_VERSION atual entrou em produção (R1 iii). Muda junto com ele. Fica
# fora de RULES_FINGERPRINT: é quando a regra vale, não o que ela decide.
RULE_VERSION_SINCE: Final = datetime(2026, 12, 23, 17, 0, tzinfo=UTC)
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
LOCAL_LLM_TIMEOUT_SECONDS = 120  # modelo na CPU (R54a); fora de RULES_FINGERPRINT
BRAVE_TIMEOUT_SECONDS = 10
RETRY_AFTER_MAX_SECONDS = 3600  # teto de Retry-After de provedor; fora de RULES_FINGERPRINT
STEP_TIME_BUDGET_SECONDS = 190  # fora de RULES_FINGERPRINT (R56)

STRONG_SOURCES: frozenset[DomainSource] = frozenset(
    {DomainSource.INFORMED, DomainSource.IMPORT_EMAIL, DomainSource.REGISTRY_EMAIL}
)

RULES_FINGERPRINT = "ea8a4d47ed3acc5d40f3214f3eea3509e2c48cd78b89d5445f53e54f0c3a9382"  # R53


def rules_fingerprint() -> str:
    """SHA-256 da representação canônica das regras (R53). Fica de fora o tempo do step (R56).

    A tabela de decisão da §6.4 (`decision.py`) é lógica, não lista: fica fora do hash e está
    travada pelos testes de `test_decision.py`.
    """
    # Imports dentro da função: os módulos das listas importam este arquivo (evita ciclo).
    from app.core.hashing import sha256_hex
    from app.services.company_matching import dossier, prompt
    from app.services.domain_discovery import blocklist, heuristic, name_similarity, pages

    canonico: dict[str, object] = {
        "constantes": {
            "RULE_VERSION": RULE_VERSION,
            "HEURISTIC_TLDS": list(HEURISTIC_TLDS),
            "MIN_LABEL_CHARS": MIN_LABEL_CHARS,
            "IDENTITY_MAX_PAGES": IDENTITY_MAX_PAGES,
            "NAME_MATCH_THRESHOLD": NAME_MATCH_THRESHOLD,
            "CORE_PHRASE_SCORE": CORE_PHRASE_SCORE,
            "MIN_NAME_KEY_CHARS": MIN_NAME_KEY_CHARS,
            "MAX_DISTINCT_ROOTS_ON_SITE": MAX_DISTINCT_ROOTS_ON_SITE,
            "EXCERPT_MAX_CHARS": EXCERPT_MAX_CHARS,
            "NAME_EXCERPT_MAX_CHARS": NAME_EXCERPT_MAX_CHARS,
            "SEARCH_RESULT_LIMIT": SEARCH_RESULT_LIMIT,
            "SEARCH_MAX_CANDIDATES": SEARCH_MAX_CANDIDATES,
            "MATCHER_MAX_CANDIDATES": MATCHER_MAX_CANDIDATES,
            "MATCHER_MAX_EVIDENCE": MATCHER_MAX_EVIDENCE,
            "PROMPT_VERSION": prompt.PROMPT_VERSION,
            "LLM_MAX_OUTPUT_TOKENS": LLM_MAX_OUTPUT_TOKENS,
            "LLM_TIMEOUT_SECONDS": LLM_TIMEOUT_SECONDS,
            "BRAVE_TIMEOUT_SECONDS": BRAVE_TIMEOUT_SECONDS,
        },
        "strong_sources": sorted(source.value for source in STRONG_SOURCES),
        "generic_words": list(heuristic.GENERIC_WORDS),
        "legal_suffixes": list(heuristic.LEGAL_SUFFIXES),
        "stopwords": list(heuristic.STOPWORDS),
        "termos_r12": [[kind.value, list(termos)] for kind, termos in pages._CATEGORY_TERMS],
        "padroes_r15_r17": {
            "nome_excerpt_max_chars": name_similarity.NAME_EXCERPT_MAX_CHARS,
            "contexto_corpo_chars": name_similarity.BODY_CONTEXT_CHARS,
            "separadores_titulo": name_similarity._TITLE_SEPARATORS.pattern,
            "url": name_similarity._URL.pattern,
            "email": name_similarity._EMAIL.pattern,
            "host": name_similarity._HOST.pattern,
        },
        "padroes_r42": {
            "verbos_ignorar": sorted(dossier._VERBS_IGNORE),
            "objetos_ignorar": sorted(dossier._OBJECTS_IGNORE),
            "prefixos_papel": [list(prefixo) for prefixo in dossier._ROLE_PREFIXES],
            "palavras_papel": sorted(dossier._ROLE_WORDS),
            "verbos_resposta": sorted(dossier._VERBS_ANSWER),
            "objetos_resposta": sorted(dossier._OBJECTS_ANSWER),
            "nomes_de_campo": [list(campo) for campo in dossier._FIELD_NAMES],
            "frases_de_sistema": [list(frase) for frase in dossier._SYSTEM_PHRASES],
        },
        "motivos_gate": sorted(
            [
                "GATE_NO_CORROBORATION",
                "GATE_NO_NAME_EVIDENCE",
                "GATE_CNPJ_CONFLICT",
                "GATE_BLOCKED_DOMAIN",
                "GATE_NO_EVIDENCE_CITED",
            ]
        ),
        "blocklist_sha256": sha256_hex(blocklist._DEFAULT_PATH.read_bytes()),
    }
    return sha256_hex(json.dumps(canonico, sort_keys=True, ensure_ascii=False))
