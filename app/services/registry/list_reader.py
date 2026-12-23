"""Leitura da lista do RadarLead: só `cnpj` e `e-mail`, em lotes (spec 02 Parte I, R18).

Usa o módulo `csv` da biblioteca padrão em streaming (decisão do dono, 2026-12-23; pedido t1-003).
Não importa nada da T1.
"""

from __future__ import annotations

import csv
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import BinaryIO

from app.services.registry.errors import REGISTRY_READ_ERROR, RegistryLoadError
from app.services.registry.list_files import MAX_HEADER_BYTES, read_header

LIST_BATCH_ROWS = 50_000  # R18: lotes de no máximo 50.000 linhas
MAX_LINE_BYTES = 65_536  # teto de linha física; acima disso o arquivo é recusado (R18)

ListLead = dict[str, str | None]


class _Framing:
    """Bytes já lidos do registro lógico em curso (teto `MAX_LINE_BYTES` vale por registro)."""

    __slots__ = ("usados",)

    def __init__(self) -> None:
        self.usados = 0


def iter_list_batches(path: Path, *, batch_size: int = LIST_BATCH_ROWS) -> Iterator[list[ListLead]]:
    """Lotes de `{"cnpj": ..., "e-mail": ...}`, até `batch_size` linhas cada (R18).

    Cabeçalho e delimitador vêm de `read_header`. Coluna ausente (`cnpj` ou `e-mail`) entrega
    `None`. Qualquer falha de leitura vira `RegistryLoadError(REGISTRY_READ_ERROR)`, levantado
    fora do `except`, sem causa nem contexto. Os lotes já entregues continuam válidos.
    """
    cabecalho = read_header(path)
    if cabecalho is None:
        raise RegistryLoadError(REGISTRY_READ_ERROR)
    delimitador, nomes = cabecalho
    pos_cnpj = _posicao(nomes, "cnpj")
    pos_email = _posicao(nomes, "e-mail")
    code: str | None = None
    try:
        yield from _stream(path, delimitador, pos_cnpj, pos_email, batch_size)
    except (UnicodeDecodeError, csv.Error, OSError, ValueError):
        code = REGISTRY_READ_ERROR
    if code is not None:
        raise RegistryLoadError(code)


def _posicao(nomes: Sequence[str], nome: str) -> int | None:
    """Primeira ocorrência do nome no cabeçalho, ou None se ausente."""
    return nomes.index(nome) if nome in nomes else None


def _stream(
    path: Path,
    delimitador: str,
    pos_cnpj: int | None,
    pos_email: int | None,
    batch_size: int,
) -> Iterator[list[ListLead]]:
    lote: list[ListLead] = []
    framing = _Framing()
    with path.open("rb") as arquivo:
        arquivo.readline(MAX_HEADER_BYTES + 1)  # o cabeçalho já foi lido por `read_header`
        leitor = csv.reader(
            _lines(arquivo, framing), delimiter=delimitador, quotechar='"', strict=True
        )
        for registro in leitor:
            framing.usados = 0
            if not registro:  # linha física em branco: pula
                continue
            lote.append(
                {"cnpj": _celula(registro, pos_cnpj), "e-mail": _celula(registro, pos_email)}
            )
            if len(lote) >= batch_size:
                yield lote
                lote = []
    if lote:
        yield lote


def _celula(registro: list[str], posicao: int | None) -> str | None:
    if posicao is None or posicao >= len(registro):
        return None
    return registro[posicao]


def _lines(arquivo: BinaryIO, framing: _Framing) -> Iterator[str]:
    """Linhas físicas em UTF-8 estrito, para o `csv` montar registros (inclusive multilinha entre
    aspas). Recusa, sem mensagem com conteúdo, linha acima do teto, registro lógico que passe do
    teto somando suas linhas físicas, e byte NUL."""
    while bruto := arquivo.readline(MAX_LINE_BYTES + 1):
        framing.usados += len(bruto)
        if len(bruto) > MAX_LINE_BYTES or framing.usados > MAX_LINE_BYTES or b"\x00" in bruto:
            raise csv.Error
        yield bruto.decode("utf-8")
