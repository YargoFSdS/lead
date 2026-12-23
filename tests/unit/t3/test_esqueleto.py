"""Esqueleto de produção da T3: módulos importam, constantes da §6.0, handlers (T3-01)."""

import importlib
from typing import Any

import pytest
from pydantic import ValidationError

from app.domain.enums import DomainSource, Step
from app.services.domain_discovery import constants as c

MODULOS = [
    *(
        f"app.services.domain_discovery.{m}"
        for m in [
            "constants",
            "views",
            "candidates",
            "heuristic",
            "blocklist",
            "pages",
            "evidence",
            "name_similarity",
            "decision",
            "evaluator",
            "shared_domains",
            "search_flow",
            "queries",
            "step_common",
            "free_handler",
            "paid_handler",
            "evaluation",
        ]
    ),
    *(
        f"app.services.company_matching.{m}"
        for m in [
            "prompt",
            "schema",
            "dossier",
            "validation",
            "gate",
            "ddd",
            "llm_matcher",
            "service",
        ]
    ),
    "app.providers.search.brave",
    "app.providers.llm.base",
    "app.providers.llm.openai_client",
]


@pytest.mark.parametrize("modulo", MODULOS)
def test_modulo_importa(modulo: str) -> None:
    importlib.import_module(modulo)


CONSTANTES: list[tuple[str, Any]] = [
    ("RULE_VERSION", "t3-rules-1"),
    ("HEURISTIC_TLDS", (".com.br", ".com")),
    ("MIN_LABEL_CHARS", 4),
    ("IDENTITY_MAX_PAGES", 4),
    ("NAME_MATCH_THRESHOLD", 0.85),
    ("CORE_PHRASE_SCORE", 0.90),
    ("MIN_NAME_KEY_CHARS", 5),
    ("MAX_DISTINCT_ROOTS_ON_SITE", 3),
    ("EXCERPT_MAX_CHARS", 200),
    ("NAME_EXCERPT_MAX_CHARS", 120),
    ("SEARCH_RESULT_LIMIT", 10),
    ("SEARCH_MAX_CANDIDATES", 5),
    ("MATCHER_MAX_CANDIDATES", 3),
    ("MATCHER_MAX_EVIDENCE", 8),
    ("LLM_MAX_OUTPUT_TOKENS", 600),
    ("LLM_TIMEOUT_SECONDS", 30),
    ("BRAVE_TIMEOUT_SECONDS", 10),
    ("STEP_TIME_BUDGET_SECONDS", 190),
]


@pytest.mark.parametrize(("nome", "valor"), CONSTANTES)
def test_constante_da_spec(nome: str, valor: Any) -> None:
    assert getattr(c, nome) == valor


def test_prompt_version() -> None:
    from app.services.company_matching.prompt import PROMPT_VERSION

    assert PROMPT_VERSION == "matcher-v1"


def test_fontes_fortes() -> None:
    assert {
        DomainSource.INFORMED,
        DomainSource.IMPORT_EMAIL,
        DomainSource.REGISTRY_EMAIL,
    } == c.STRONG_SOURCES


def test_rules_fingerprint_ainda_nao_implementado() -> None:
    assert c.RULES_FINGERPRINT == ""
    with pytest.raises(NotImplementedError, match=r"^T3: rules_fingerprint$"):
        c.rules_fingerprint()


def test_handlers_tem_a_etapa_certa() -> None:
    from app.services.domain_discovery.blocklist import Blocklist
    from app.services.domain_discovery.free_handler import DomainFreeHandler
    from app.services.domain_discovery.paid_handler import DomainPaidHandler

    assert DomainFreeHandler.step is Step.DOMAIN_FREE
    assert DomainPaidHandler.step is Step.DOMAIN_PAID
    assert Blocklist({}) is not None


def test_build_handler_continua_passagem() -> None:
    from app.services._stub import PassThroughHandler
    from app.services.domain_discovery import free_handler, paid_handler

    assert isinstance(free_handler.build_handler(None), PassThroughHandler)  # type: ignore[arg-type]
    assert isinstance(paid_handler.build_handler(None), PassThroughHandler)  # type: ignore[arg-type]


def test_matcher_output_recusa_campo_extra() -> None:
    from app.services.company_matching.schema import MatcherOutput

    with pytest.raises(ValidationError):
        MatcherOutput.model_validate({"results": [], "extra": 1})
    assert MatcherOutput.model_validate({"results": []}).results == []
