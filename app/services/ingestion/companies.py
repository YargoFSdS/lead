"""Planejamento puro do lote de empresas (spec 01 §5, §6 R2 a R6 e R11; desenho interno da T1).

Funções puras: não importam banco, HTTP nem relógio. Recebem tudo por parâmetro.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from app.core.normalize import CnpjError, normalize_cnpj, strip_cpf
from app.domain.enums import ContactOrigin, ContactType, DomainLinkKind, DomainSource
from app.services.ingestion.rows import CsvRow
from app.services.ingestion.text import clean_text, normalize_uf

REJECT_CNPJ_MISSING = "IMPORT_CNPJ_MISSING"
REJECT_DUPLICATE_IN_FILE = "IMPORT_DUPLICATE_IN_FILE"
WARN_UF_INVALID = "uf_invalid"
WARN_VALUE_TRUNCATED = "value_truncated"


@dataclass(frozen=True, slots=True)
class PlannedCompany:
    cnpj: str
    legal_name: str | None
    trade_name: str | None
    city: str | None
    state: str | None


@dataclass(frozen=True, slots=True)
class PlannedContact:
    cnpj: str
    type: ContactType
    value: str
    origin: ContactOrigin


@dataclass(frozen=True, slots=True)
class PlannedLink:
    cnpj: str
    fqdn: str
    kind: DomainLinkKind
    source: DomainSource
    from_contact: tuple[ContactType, str] | None  # contato de que o vínculo deriva


@dataclass(frozen=True, slots=True)
class BatchPlan:
    companies: tuple[PlannedCompany, ...] = ()
    contacts: tuple[PlannedContact, ...] = ()
    links: tuple[PlannedLink, ...] = ()
    rejections: tuple[tuple[int, str], ...] = ()  # (line, reason)
    warnings: Mapping[str, int] = field(default_factory=dict)
    cpf_removed: int = 0
    contacts_suppressed: int = 0
    lead_states: Mapping[str, int] = field(default_factory=dict)


def plan_batch(
    rows: Sequence[CsvRow],
    *,
    seen_cnpjs: set[str],
    is_free_domain: Callable[[str], bool],
) -> BatchPlan:
    """Planeja um lote do CSV genérico. Acrescenta a `seen_cnpjs` os CNPJs aceitos."""
    companies: list[PlannedCompany] = []
    rejections: list[tuple[int, str]] = []
    warnings: dict[str, int] = {}
    cpf_removed = 0

    for row in rows:
        raw_cnpj = row.cells.get("cnpj", "").strip()
        if not raw_cnpj:
            rejections.append((row.line, REJECT_CNPJ_MISSING))
            continue
        try:
            cnpj = normalize_cnpj(raw_cnpj)
        except CnpjError as error:
            rejections.append((row.line, error.reason))
            continue
        if cnpj in seen_cnpjs:
            rejections.append((row.line, REJECT_DUPLICATE_IN_FILE))
            continue
        seen_cnpjs.add(cnpj)

        legal_name, legal_cut, legal_cpf = _clean_name(row.cells.get("razao_social"))
        trade_name, trade_cut, trade_cpf = _clean_name(row.cells.get("nome_fantasia"))
        city, city_cut = clean_text(row.cells.get("cidade"))
        state = _clean_state(row.cells.get("uf"), warnings)

        for truncated in (legal_cut, trade_cut, city_cut):
            if truncated:
                _count(warnings, WARN_VALUE_TRUNCATED)
        cpf_removed += legal_cpf + trade_cpf
        companies.append(PlannedCompany(cnpj, legal_name, trade_name, city, state))

    return BatchPlan(
        companies=tuple(companies),
        rejections=tuple(rejections),
        warnings=warnings,
        cpf_removed=cpf_removed,
    )


def _clean_name(raw: str | None) -> tuple[str | None, bool, int]:
    """R5 e R6 para razão social e nome fantasia: (valor, truncou, CPF removido: 0 ou 1)."""
    if raw is None:
        return None, False, 0
    without_cpf = strip_cpf(raw)
    removed = without_cpf != " ".join(raw.split())
    value, truncated = clean_text(without_cpf)
    return value, truncated, 1 if removed else 0


def _clean_state(raw: str | None, warnings: dict[str, int]) -> str | None:
    if raw is None:
        return None
    state = normalize_uf(raw)
    if state is None:
        _count(warnings, WARN_UF_INVALID)
    return state


def _count(counter: dict[str, int], key: str) -> None:
    counter[key] = counter.get(key, 0) + 1
