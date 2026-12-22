"""Leitor do CSV: cabeçalho, formato e defeitos de cabeçalho (spec 01 §5, R1, R15, R21, R27).

T1-13: só o cabeçalho. Os lotes (`iter_batches`) são da T1-14.
"""

from __future__ import annotations

import codecs
import csv
from collections.abc import Collection, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

import polars as pl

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
from app.services.ingestion.rows import CsvRow

# R1: as 8 colunas do CSV genérico (já normalizadas).
GENERIC_COLUMNS: frozenset[str] = frozenset(
    {"cnpj", "razao_social", "nome_fantasia", "cidade", "uf", "website", "email", "telefone"}
)
# R18: as três colunas reconhecidas do CSV de decisões de revisão.
REVIEW_COLUMNS: frozenset[str] = frozenset({"company_domain_id", "decisao", "motivo_decisao"})

IMPORT_BATCH_SIZE = 1000  # R14
MAX_HEADER_BYTES = (
    65_536  # teto da primeira linha; sem quebra de linha o arquivo não é lido inteiro
)

_LINE = "__line"
_BLOCK = 1024 * 1024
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
        # Sem quebra de linha, `readline()` sem teto leria o arquivo inteiro (R15).
        raw = arquivo.readline(MAX_HEADER_BYTES + 1)
    if len(raw) > MAX_HEADER_BYTES:
        raise ImportFileError(IMPORT_CSV_PARSE_ERROR) from None
    return raw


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


def iter_batches(
    source: CsvSource, *, batch_size: int = IMPORT_BATCH_SIZE
) -> Iterator[list[CsvRow]]:
    """Lotes de até `batch_size` linhas (R14). Síncrono e bloqueante.

    Leitura lazy sem cabeçalho (a primeira linha, com o BOM, já foi lida em `open_*`), todas as
    colunas como texto, UTF-8 estrito, linha curta completada e longa truncada. Só as colunas lidas
    saem do Polars (R27). Qualquer erro do Polars vira `ImportFileError`, sem causa nem mensagem.
    """
    names = [f"c{position}" for position in range(source.width)]
    keep = [pl.col(f"c{position}").alias(name) for position, name in source.columns]
    try:
        frame = pl.scan_csv(
            source.path,
            has_header=False,
            skip_lines=1,
            separator=source.delimiter,
            schema=dict.fromkeys(names, pl.String),
            infer_schema=False,
            encoding="utf8",
            truncate_ragged_lines=True,
            missing_columns="insert",
            extra_columns="ignore",
            row_index_name=_LINE,
            row_index_offset=2,
        ).select(pl.col(_LINE), *keep)
        pending: list[CsvRow] = []
        for chunk in frame.collect_batches(chunk_size=batch_size):
            pending.extend(_rows(chunk))
            while len(pending) >= batch_size:
                yield pending[:batch_size]
                pending = pending[batch_size:]
        if pending:
            yield pending
    except pl.exceptions.PolarsError:
        raise ImportFileError(_failure_code(source.path)) from None


def _rows(chunk: pl.DataFrame) -> Iterator[CsvRow]:
    """Linhas do pedaço; célula nula, vazia ou só com espaços não entra (R1)."""
    for record in chunk.iter_rows(named=True):
        line = record.pop(_LINE)
        cells = {name: value for name, value in record.items() if value and value.strip()}
        yield CsvRow(line=line, cells=cells)


def _failure_code(path: Path) -> str:
    """Escolhe o código sem ler a mensagem do Polars: nova decodificação em blocos de 1 MiB."""
    decoder = codecs.getincrementaldecoder("utf-8")()
    try:
        with path.open("rb") as arquivo:
            while block := arquivo.read(_BLOCK):
                decoder.decode(block)
        decoder.decode(b"", final=True)
    except UnicodeDecodeError:
        return IMPORT_ENCODING_INVALID
    return IMPORT_CSV_PARSE_ERROR
