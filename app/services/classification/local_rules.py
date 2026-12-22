"""Regras de parte local do e-mail (spec 05 §6.1 R2, R3, R4 e R7). Funções puras.

Módulo interno da T5 (plano T5, P6): não é contrato público, por isso não aparece em `__init__`.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final

from app.domain.enums import Department
from app.services.classification.dictionary import LOCAL_TERMS
from app.services.classification.normalize import normalize_local
from app.services.classification.rules import RuleKind, RuleMatch

# Índices montados na importação: termo -> departamento, e os termos de 6+ caracteres
# em ordem decrescente de tamanho (R4: vence o mais longo).
_TERM_DEPARTMENT: Final[Mapping[str, Department]] = {
    term: department for department, terms in LOCAL_TERMS.items() for term in terms
}
_PREFIX_MIN_LENGTH: Final = 6
_PREFIX_MIN_EXTRA: Final = 2
_PREFIX_TERMS: Final[tuple[str, ...]] = tuple(
    sorted(
        (term for term in _TERM_DEPARTMENT if len(term) >= _PREFIX_MIN_LENGTH),
        key=len,
        reverse=True,
    )
)
_BRAND_MIN_LENGTH: Final = 5


def _match_token(tokens: tuple[str, ...]) -> Department | None:
    # Vence o primeiro token, da esquerda, de departamento específico; senão GENERAL, se houver.
    has_general = False
    for token in tokens:
        department = _TERM_DEPARTMENT.get(token)
        if department is None:
            continue
        if department is not Department.GENERAL:
            return department
        has_general = True
    return Department.GENERAL if has_general else None


def _match_prefix(token: str) -> Department | None:
    for term in _PREFIX_TERMS:
        if token.startswith(term) and len(token) - len(term) >= _PREFIX_MIN_EXTRA:
            return _TERM_DEPARTMENT[term]
    return None


def match_local(value: str) -> RuleMatch | None:
    local = normalize_local(value)

    exact = _TERM_DEPARTMENT.get(local.compact)
    if exact is not None:
        return RuleMatch(RuleKind.LOCAL_EXACT, exact)

    by_token = _match_token(local.tokens)
    if by_token is not None:
        return RuleMatch(RuleKind.LOCAL_TOKEN, by_token)

    if len(local.tokens) == 1:
        by_prefix = _match_prefix(local.tokens[0])
        if by_prefix is not None:
            return RuleMatch(RuleKind.LOCAL_PREFIX, by_prefix)

    return None


def match_brand(value: str, site_registrable_domain: str | None) -> RuleMatch | None:
    if site_registrable_domain is None:
        return None
    label = site_registrable_domain.split(".")[0].replace("-", "").lower()
    if len(label) < _BRAND_MIN_LENGTH:
        return None
    if label in normalize_local(value).compact:
        return RuleMatch(RuleKind.LOCAL_BRAND, Department.GENERAL)
    return None
