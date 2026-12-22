"""Leitor do CSV: cabeçalho, formato e defeitos de cabeçalho (spec 01 §5, R1, R15, R21, R27).

T1-13: só o cabeçalho. Os lotes (`iter_batches`) são da T1-14.
"""

from __future__ import annotations

import csv
import unicodedata
from collections.abc import Collection, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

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

# Teto de linha física (e, portanto, de célula; o maior valor útil tem 255 caracteres), R14/R15:
# acima disso o arquivo é recusado com IMPORT_CSV_PARSE_ERROR. Contado por nós em `_lines`; o
# limite global do módulo csv (padrão 131072, maior que o teto) não é alterado aqui.
MAX_CELL_BYTES = 65_536
MAX_BATCH_BYTES = 8_388_608  # o lote também fecha por bytes acumulados (R14)

_BOM = b"\xef\xbb\xbf"
_RADARLEAD_RECOGNIZED: frozenset[str] = RADARLEAD_USED_COLUMNS | {"id"}
# Assinaturas de compressão/contêiner: arquivo que não é texto CSV (R15).
_BINARY_SIGNATURES: tuple[bytes, ...] = (
    b"\x1f\x8b",  # gzip
    b"\x28\xb5\x2f\xfd",  # zstd
    b"PK\x03\x04",  # zip
)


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
    # Não é texto: contêiner/compressão ou controle no cabeçalho -> bytes que não são CSV UTF-8
    # (R15, IMPORT_ENCODING_INVALID; o código de "análise" é para erro no meio do arquivo).
    if line.startswith(_BINARY_SIGNATURES):
        raise ImportFileError(IMPORT_ENCODING_INVALID) from None
    text = _decode(line)
    if text is None or any(unicodedata.category(ch) == "Cc" and ch != "\t" for ch in text):
        raise ImportFileError(IMPORT_ENCODING_INVALID)
    return text


def _decode(line: bytes) -> str | None:
    try:
        return line.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _delimiter(text: str) -> str:
    """R1: ';' se a linha tem ';' e não tem ','; senão ','."""
    return ";" if ";" in text and "," not in text else ","


def _names(text: str, delimiter: str) -> list[str]:
    """Nomes de coluna com strip() e lower(). Erro do csv vira IMPORT_CSV_PARSE_ERROR (R15)."""
    fields: list[str] | None
    try:
        fields = next(csv.reader([text], delimiter=delimiter), [])
    except csv.Error:
        fields = None
    if fields is None:  # levantado fora do `except`: sem contexto com trecho do arquivo
        raise ImportFileError(IMPORT_CSV_PARSE_ERROR)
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
    """Lotes de até `batch_size` linhas (R14). Síncrono e bloqueante. Um lote pode vir vazio: linhas
    em branco também contam bytes, e o lote fecha ao passar do teto para devolver o controle.

    Streaming com o módulo `csv` da stdlib: memória limitada a um lote mais uma linha, qualquer
    que seja o tamanho do arquivo. Linha física ou célula acima de `MAX_CELL_BYTES` recusa o
    arquivo (IMPORT_CSV_PARSE_ERROR). UTF-8 estrito, linha curta completada e longa truncada. Só as
    colunas lidas entram em `CsvRow` (R27). Qualquer falha vira `ImportFileError` só com o código,
    levantado fora do `except`, sem causa nem contexto.
    """
    code: str | None = None
    try:
        yield from _stream(source, batch_size)
    except UnicodeDecodeError:
        code = IMPORT_ENCODING_INVALID
    except (csv.Error, OSError, ValueError, MemoryError):
        code = IMPORT_CSV_PARSE_ERROR
    if code is not None:
        raise ImportFileError(code)


class _Framing:
    """Estado compartilhado entre `_lines` e o consumidor: bytes e fim de registro."""

    __slots__ = ("in_record", "record_bytes")

    def __init__(self) -> None:
        self.in_record = False
        self.record_bytes = 0


def _stream(source: CsvSource, batch_size: int) -> Iterator[list[CsvRow]]:
    columns = source.columns
    pending: list[CsvRow] = []
    pending_bytes = 0
    framing = _Framing()
    with source.path.open("rb") as arquivo:
        arquivo.readline(MAX_HEADER_BYTES + 1)  # o cabeçalho (com BOM) já foi lido em `open_*`
        reader = csv.reader(
            _lines(arquivo, framing), delimiter=source.delimiter, quotechar='"', strict=True
        )
        for record in reader:
            framing.in_record = False
            if not record:  # linha física em branco: pula, a numeração segue a do arquivo
                pending_bytes += framing.record_bytes
                if pending_bytes >= MAX_BATCH_BYTES:  # o consumidor também precisa ter a vez
                    yield pending
                    pending = []
                    pending_bytes = 0
                continue
            cells = {
                name: record[position]
                for position, name in columns
                if position < len(record) and record[position].strip()
            }
            pending.append(CsvRow(line=reader.line_num + 1, cells=cells))
            pending_bytes += framing.record_bytes
            if len(pending) >= batch_size or pending_bytes >= MAX_BATCH_BYTES:
                yield pending
                pending = []
                pending_bytes = 0
    if pending:
        yield pending


def _lines(arquivo: BinaryIO, framing: _Framing) -> Iterator[str]:
    """Linhas físicas em UTF-8 estrito. Recusa (sem mensagem, nunca com conteúdo): linha acima do
    teto, NUL, e registro que ocupe mais de uma linha física (aspas abertas ou quebra dentro de
    aspas), que deixaria o csv acumular linhas seguintes."""
    while raw := arquivo.readline(MAX_CELL_BYTES + 1):
        if len(raw) > MAX_CELL_BYTES and not raw.endswith(b"\n"):
            raise csv.Error
        if framing.in_record or b"\x00" in raw:
            raise csv.Error
        framing.in_record = True
        framing.record_bytes = len(raw)
        yield raw.decode("utf-8")
