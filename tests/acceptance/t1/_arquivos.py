"""Geração de arquivos CSV dos cenários da T1 (funções auxiliares, sem steps)."""

from __future__ import annotations

import csv
import io
from collections.abc import Mapping, Sequence
from pathlib import Path

from tests.fixtures.cnpj import CnpjFactory


def escreve_csv(
    caminho: Path,
    cabecalho: Sequence[str],
    linhas: Sequence[Mapping[str, str]],
    *,
    delimitador: str = ",",
    bom: bool = False,
    crlf: bool = False,
) -> list[str]:
    """Grava o CSV em UTF-8 e devolve os valores de célula não vazios (para conferir privacidade).

    As chaves de `linhas` são os nomes normalizados (`strip().lower()`) das colunas de `cabecalho`;
    coluna sem valor na linha vira célula vazia.
    """
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=delimitador, lineterminator="\r\n" if crlf else "\n")
    writer.writerow(cabecalho)
    valores: list[str] = []
    for linha in linhas:
        campos = [linha.get(coluna.strip().lower(), "") for coluna in cabecalho]
        writer.writerow(campos)
        valores.extend(campo for campo in campos if campo)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_bytes((b"\xef\xbb\xbf" if bom else b"") + buffer.getvalue().encode("utf-8"))
    return valores


def empresas_ficticias(cnpj_factory: CnpjFactory, n: int) -> list[dict[str, str]]:
    """`n` empresas com CNPJ numérico de dígito válido e razão social fictícia."""
    return [
        {"cnpj": cnpj_factory.numeric(), "razao_social": f"Empresa Exemplo {i} Ltda"}
        for i in range(1, n + 1)
    ]
