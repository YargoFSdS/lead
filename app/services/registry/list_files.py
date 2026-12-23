"""Descoberta dos arquivos da lista do RadarLead (spec 02 Parte I, R17; I.5 e I.8)."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

from app.services.registry.errors import (
    REGISTRY_DIR_NOT_FOUND,
    REGISTRY_FILES_MISSING,
    REGISTRY_READ_ERROR,
    RegistryLoadError,
)

RADARLEAD_SIGNATURE: frozenset[str] = frozenset({"id", "cnpj", "estado", "via/origem"})
MAX_HEADER_BYTES = 64 * 1024
_BOM = b"\xef\xbb\xbf"


@dataclass(frozen=True)
class ListFiles:
    accepted: tuple[Path, ...]
    ignored: int


def read_header(path: Path) -> tuple[str, tuple[str, ...]] | None:
    """Lê só a primeira linha e devolve (delimitador, nomes em minúsculas), ou None se inútil."""
    bruto: bytes | None = None
    try:
        with path.open("rb") as arquivo:
            bruto = arquivo.readline(MAX_HEADER_BYTES + 1)
    except OSError:
        bruto = None
    if bruto is None:
        raise RegistryLoadError(REGISTRY_READ_ERROR)
    if len(bruto) > MAX_HEADER_BYTES:
        return None
    try:
        linha: str | None = bruto.removeprefix(_BOM).decode("utf-8")
    except UnicodeDecodeError:
        linha = None
    if linha is None:
        raise RegistryLoadError(REGISTRY_READ_ERROR)
    linha = linha.rstrip("\r\n")
    if not linha.strip():
        return None
    delimitador = ";" if ";" in linha and "," not in linha else ","
    try:
        campos = next(csv.reader([linha], delimiter=delimitador), [])
    except csv.Error:
        return None
    return delimitador, tuple(campo.strip().lower() for campo in campos)


def find_list_files(directory: Path) -> ListFiles:
    if not directory.is_dir():
        raise RegistryLoadError(REGISTRY_DIR_NOT_FOUND)
    aceitos: list[Path] = []
    ignorados = 0
    entradas: list[Path] | None = None
    try:
        entradas = sorted(directory.iterdir(), key=lambda p: p.name)
    except OSError:
        entradas = None
    if entradas is None:
        raise RegistryLoadError(REGISTRY_READ_ERROR)
    for entrada in entradas:
        if entrada.is_symlink() or not entrada.is_file():
            continue
        if not entrada.name.lower().endswith(".csv"):
            continue
        cabecalho = read_header(entrada)
        if cabecalho is not None and frozenset(cabecalho[1]) >= RADARLEAD_SIGNATURE:
            aceitos.append(entrada)
        else:
            ignorados += 1
    if not aceitos:
        raise RegistryLoadError(REGISTRY_FILES_MISSING)
    return ListFiles(accepted=tuple(aceitos), ignored=ignorados)
