"""Extração e gravação de evidências (spec 03, R15, R17, R18)."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.core.normalize import CnpjError, cnpj_root, normalize_cnpj
from app.repositories.types import EvidenceCreate
from app.services.domain_discovery.name_similarity import NameMatch


@dataclass(frozen=True, slots=True)
class CnpjFindings:
    exact: bool
    same_root: bool
    other_root: bool
    distinct_roots: int


@dataclass(frozen=True, slots=True)
class PageFindings:
    url: str
    cnpjs: tuple[str, ...]
    locality: str | None
    ddd: str | None
    name: NameMatch | None


_LETTER_OR_DIGIT = r"[^\W_]"
# Padrão A (formatado, alfanumérico, sem distinção de caixa) ou B (14 dígitos seguidos);
# letra ou dígito colado antes ou depois invalida o achado.
_CNPJ_TOKEN_RE = re.compile(
    rf"(?<!{_LETTER_OR_DIGIT})"
    r"(?:[0-9A-Za-z]{2}\.[0-9A-Za-z]{3}\.[0-9A-Za-z]{3}/[0-9A-Za-z]{4}-[0-9]{2}|[0-9]{14})"
    rf"(?!{_LETTER_OR_DIGIT})"
)


def extract_cnpjs(text: str) -> list[str]:
    valid: list[str] = []
    for match in _CNPJ_TOKEN_RE.finditer(text):
        try:
            valid.append(normalize_cnpj(match.group(0)))
        except CnpjError:
            continue
    return list(dict.fromkeys(valid))


def classify_cnpjs(found: Sequence[str], company_cnpj: str) -> CnpjFindings:
    company_root = cnpj_root(company_cnpj)
    return CnpjFindings(
        exact=company_cnpj in found,
        same_root=any(c != company_cnpj and cnpj_root(c) == company_root for c in found),
        other_root=any(cnpj_root(c) != company_root for c in found),
        distinct_roots=len({cnpj_root(c) for c in found}),
    )


def find_locality(text: str, city: str | None, state: str | None) -> str | None:
    raise NotImplementedError("T3: find_locality")


def find_ddd(text: str, state: str | None) -> str | None:
    raise NotImplementedError("T3: find_ddd")


def redact(text: str) -> str:
    raise NotImplementedError("T3: redact")


def build_evidence(
    findings: Sequence[PageFindings],
    *,
    company_cnpj: str,
    domain_id: UUID,
    company_id: UUID,
    now: datetime,
) -> list[EvidenceCreate]:
    raise NotImplementedError("T3: build_evidence")
