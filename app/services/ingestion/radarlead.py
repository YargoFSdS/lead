"""Lista do RadarLead: funções puras (ADR-0008; spec 01 §5, R21 a R23, R25, R26)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from app.services.ingestion.rows import CsvRow

# R21: as quatro colunas que identificam a lista (já normalizadas: strip() e lower()).
RADARLEAD_SIGNATURE: frozenset[str] = frozenset({"id", "cnpj", "estado", "via/origem"})

# R22: as 11 colunas lidas, já normalizadas.
RADARLEAD_USED_COLUMNS: frozenset[str] = frozenset(
    {
        "cnpj",
        "razão social",
        "nome",
        "município",
        "uf",
        "site",
        "e-mail",
        "telefone",
        "telefone 2",
        "whatsapp",
        "estado",
    }
)

# R21: as 34 colunas do cabeçalho real (docs/provider-contracts.md), já normalizadas.
RADARLEAD_KNOWN_COLUMNS: frozenset[str] = frozenset(
    {
        "id",
        "uf",
        "município",
        "bairro",
        "nome",
        "porte",
        "mei?",
        "estado",
        "via/origem",
        "prova",
        "telefone",
        "tipo tel",
        "telefone 2",
        "whatsapp",
        "estado whatsapp",
        "e-mail",
        "tipo e-mail",
        "site",
        "cnpj no site?",
        "instagram",
        "facebook",
        "outras redes",
        "app setor",
        "url app setor",
        "unidades/rede",
        "parceiros endereço",
        "qtd sócios",
        "endereço completo",
        "cep",
        "cnpj",
        "razão social",
        "data abertura",
        "fonte",
        "atualizado em",
    }
)

# R22: nome normalizado da coluna do RadarLead -> chave do CSV genérico (só as que entram em cells).
_GENERIC_KEYS: dict[str, str] = {
    "cnpj": "cnpj",
    "razão social": "razao_social",
    "nome": "nome_fantasia",
    "município": "cidade",
    "uf": "uf",
    "site": "website",
    "e-mail": "email",
    "telefone": "telefone",
}

_PROTECTED_START = ("=", "+", "-", "@")
_PHONE_MARKS = frozenset("0123456789 +()-.")
_DIGITS = frozenset("0123456789")
_LEAD_STATES = {
    "confirmado": "confirmed",
    "indício": "hint",
    "indicio": "hint",
    "não achado": "not_found",
    "nao achado": "not_found",
}


@dataclass(frozen=True, slots=True)
class RadarLeadRow:
    row: CsvRow  # chaves do CSV genérico: cnpj, razao_social, nome_fantasia, cidade, uf, ...
    phone_2: str | None  # célula "Telefone 2"
    whatsapp: str | None  # célula "WhatsApp"
    lead_state: str  # resultado de classify_lead_state


def is_radarlead_header(columns: Sequence[str]) -> bool:
    return set(columns) >= RADARLEAD_SIGNATURE


def unprotect_cell(raw: str | None) -> str | None:
    if raw is None or not raw.startswith("'"):
        return raw
    rest = raw[1:]  # só um apóstrofo sai
    if rest.startswith(("\t", "\r")):
        return rest
    # Apóstrofos seguidos (''+55) também são pulados antes de olhar o primeiro caractere útil.
    if rest.lstrip(" '").startswith(_PROTECTED_START):
        return rest
    return raw


def classify_lead_state(raw: str | None) -> str:
    if raw is None:
        return "other"
    return _LEAD_STATES.get(raw.strip().casefold(), "other")


def is_plain_phone_cell(text: str) -> bool:
    # D1: a coluna WhatsApp só vai a normalize_phone_br se for número "simples".
    return any(ch in _DIGITS for ch in text) and all(ch in _PHONE_MARKS for ch in text)


def to_generic_row(row: CsvRow) -> RadarLeadRow:
    cells: dict[str, str] = {}
    for source, target in _GENERIC_KEYS.items():
        value = unprotect_cell(row.cells.get(source))
        if value is not None:
            cells[target] = value
    return RadarLeadRow(
        row=CsvRow(line=row.line, cells=cells),
        phone_2=unprotect_cell(row.cells.get("telefone 2")),
        whatsapp=unprotect_cell(row.cells.get("whatsapp")),
        lead_state=classify_lead_state(unprotect_cell(row.cells.get("estado"))),
    )
