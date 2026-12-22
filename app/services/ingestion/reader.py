"""Leitor do CSV: cabeçalho, formato e defeitos de cabeçalho (spec 01 §5, R1, R15, R21, R27).

T1-13: só o cabeçalho. Os lotes (`iter_batches`) são da T1-14.
"""

from __future__ import annotations

import csv
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from pathlib import Path

from app.services.ingestion.errors import (
    IMPORT_CSV_PARSE_ERROR,
    IMPORT_DUPLICATE_COLUMN,
    IMPORT_ENCODING_INVALID,
    IMPORT_FILE_EMPTY,
    IMPORT_MISSING_REQUIRED_COLUMN,
    ImportFileError,
)
from app.services.ingestion.radarlead import (
    RADARLEAD_KNOWN_COLUMNS,
    RADARLEAD_USED_COLUMNS,
    is_radarlead_header,
)

# R1: as 8 colunas do CSV genérico (já normalizadas).
GENERIC_COLUMNS: frozenset[str] = frozenset(
    {"cnpj", "razao_social", "nome_fantasia", "cidade", "uf", "website", "email", "telefone"}
)
# R18: as três colunas reconhecidas do CSV de decisões de revisão.
REVIEW_COLUMNS: frozenset[str] = frozenset({"company_domain_id", "decisao", "motivo_decisao"})

_BOM = b"\xef\xbb\xbf"
_RADARLEAD_RECOGNIZED: frozenset[str] = RADARLEAD_USED_COLUMNS | {"id"}


@dataclass(frozen=True, slots=True)
class CsvSource:
    path: Path
    fmt: str  # "generic" | "radarlead" | "review"
    delimiter: str  # "," | ";"
    width: int  # número de colunas do cabeçalho
    columns: tuple[tuple[int, str], ...]  # (posição no cabeçalho, nome normalizado) das lidas
    unknown_columns: int


def open_companies_csv(path: Path) -> CsvSource:
    """Lê só o cabeçalho e decide o formato (R1, R21). Defeito levanta ImportFileError."""
    text = _header_text(_read_first_line(path))
    delimiter = _delimiter(text)
    names = _names(text, delimiter)
    if is_radarlead_header(names):
        # A assinatura garante `cnpj`; `id` é reconhecida e não é lida.
        _check_header(names, required=(), recognized=_RADARLEAD_RECOGNIZED)
        return _source(
            path,
            "radarlead",
            delimiter,
            names,
            read=RADARLEAD_USED_COLUMNS,
            known=RADARLEAD_KNOWN_COLUMNS,
        )
    _check_header(names, required=("cnpj",), recognized=GENERIC_COLUMNS)
    return _source(path, "generic", delimiter, names, read=GENERIC_COLUMNS, known=GENERIC_COLUMNS)


def open_review_csv(path: Path) -> CsvSource:
    """Lê só o cabeçalho do CSV de decisões de revisão (R18)."""
    text = _header_text(_read_first_line(path))
    delimiter = _delimiter(text)
    names = _names(text, delimiter)
    _check_header(
        names,
        required=("company_domain_id", "decisao"),
        recognized=REVIEW_COLUMNS,
    )
    return _source(path, "review", delimiter, names, read=REVIEW_COLUMNS, known=REVIEW_COLUMNS)


def _read_first_line(path: Path) -> bytes:
    with path.open("rb") as arquivo:
        return arquivo.readline()


def _header_text(raw_line: bytes) -> str:
    """Tira BOM, quebra de linha e \\r final. Vazio ou só espaços -> IMPORT_FILE_EMPTY (R15)."""
    line = raw_line.removeprefix(_BOM)
    if line.endswith(b"\n"):
        line = line[:-1]
    if line.endswith(b"\r"):
        line = line[:-1]
    if not line.strip():
        raise ImportFileError(IMPORT_FILE_EMPTY) from None
    try:
        return line.decode("utf-8")
    except UnicodeDecodeError:
        raise ImportFileError(IMPORT_ENCODING_INVALID) from None


def _delimiter(text: str) -> str:
    """R1: ';' se a linha tem ';' e não tem ','; senão ','."""
    return ";" if ";" in text and "," not in text else ","


def _names(text: str, delimiter: str) -> list[str]:
    """Nomes de coluna com strip() e lower(). Erro do csv vira IMPORT_CSV_PARSE_ERROR (R15)."""
    try:
        fields = next(csv.reader([text], delimiter=delimiter), [])
    except csv.Error:
        raise ImportFileError(IMPORT_CSV_PARSE_ERROR) from None
    return [name.strip().lower() for name in fields]


def _check_header(
    names: Sequence[str], *, required: Collection[str], recognized: Collection[str]
) -> None:
    """R15: obrigatória ausente, depois reconhecida repetida. A mensagem é só o código."""
    for column in required:
        if column not in names:
            raise ImportFileError(IMPORT_MISSING_REQUIRED_COLUMN)
    seen: set[str] = set()
    for name in names:
        if name not in recognized:
            continue
        if name in seen:
            raise ImportFileError(IMPORT_DUPLICATE_COLUMN)
        seen.add(name)


def _source(
    path: Path,
    fmt: str,
    delimiter: str,
    names: Sequence[str],
    *,
    read: Collection[str],
    known: Collection[str],
) -> CsvSource:
    columns = tuple((position, name) for position, name in enumerate(names) if name in read)
    unknown = sum(1 for name in names if name not in known)
    return CsvSource(
        path=path,
        fmt=fmt,
        delimiter=delimiter,
        width=len(names),
        columns=columns,
        unknown_columns=unknown,
    )
