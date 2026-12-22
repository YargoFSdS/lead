"""Regras de contexto (spec 05 §6.1 R6): rótulo vizinho, contactType e tipo de página.

A janela (80 caracteres) é aplicada por `fold_context`/`fold_hint` antes de qualquer
casamento, então o custo não depende do tamanho da entrada.
"""

from __future__ import annotations

import re
from typing import Final

from app.domain.enums import Department, PageKind
from app.services.classification.dictionary import CONTEXT_TERMS
from app.services.classification.normalize import FoldedText, fold_context, fold_hint
from app.services.classification.rules import RuleKind, RuleMatch

_ACRONYM_MAX_LEN: Final = 3

# Letra ou dígito Unicode delimita; sublinhado, pontuação e as pontas do texto não.
_Entry = tuple[re.Pattern[str], Department, int, bool]


def _compile() -> tuple[_Entry, ...]:
    entries: list[_Entry] = []
    for department, terms in CONTEXT_TERMS.items():
        for term in terms:
            pattern = re.compile(r"(?<![^\W_])" + re.escape(term) + r"(?![^\W_])")
            entries.append((pattern, department, len(term), len(term) <= _ACRONYM_MAX_LEN))
    return tuple(entries)


_ENTRIES: Final = _compile()

_PAGE_KIND_DEPARTMENT: Final[dict[PageKind, Department]] = {
    PageKind.CAREERS: Department.HUMAN_RESOURCES,
    PageKind.SUPPORT: Department.CUSTOMER_SERVICE,
    PageKind.CONTACT: Department.GENERAL,
}


def _best_department(folded: FoldedText) -> Department | None:
    best_key: tuple[int, int] | None = None
    best: Department | None = None
    for pattern, department, length, is_acronym in _ENTRIES:
        for found in pattern.finditer(folded.lowered):
            if is_acronym and not folded.cased[found.start() : found.end()].isupper():
                continue
            key = (found.end(), length)
            if best_key is None or key > best_key:
                best_key, best = key, department
    return best


def _match(folded: FoldedText, kind: RuleKind) -> RuleMatch | None:
    department = _best_department(folded)
    return None if department is None else RuleMatch(kind, department)


def match_structured(hint: str | None) -> RuleMatch | None:
    return _match(fold_hint(hint), RuleKind.STRUCTURED)


def match_label(context: str) -> RuleMatch | None:
    return _match(fold_context(context), RuleKind.CONTEXT_LABEL)


def match_page_kind(page_kind: PageKind | None) -> RuleMatch | None:
    if page_kind is None:
        return None
    department = _PAGE_KIND_DEPARTMENT.get(page_kind)
    return None if department is None else RuleMatch(RuleKind.PAGE_KIND, department)
