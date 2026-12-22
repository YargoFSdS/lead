"""Linha de CSV lida pela importação (spec 01 §5; desenho interno da T1, R14)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class CsvRow:
    line: int  # número da linha no arquivo (cabeçalho = 1, primeiro registro = 2)
    cells: Mapping[str, str]  # nome normalizado da coluna -> texto cru; vazia não entra
