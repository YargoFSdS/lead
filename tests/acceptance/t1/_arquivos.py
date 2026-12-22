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


_FIXTURES_T1 = Path(__file__).resolve().parents[2] / "fixtures" / "t1"


def fila_de_revisao(
    caminho: Path,
    *,
    delimitador: str = ",",
    bom: bool = False,
    crlf: bool = False,
    colunas_reordenadas: bool = False,
    cabecalho_maiusculas: bool = False,
) -> list[str]:
    """Grava a fila de revisão de 19 colunas (fixture) com a variação pedida.

    Devolve as células não vazias. Variações da spec 01 R18: delimitador, BOM e CRLF,
    ordem das colunas e cabeçalho em maiúsculas.
    """
    with (_FIXTURES_T1 / "revisao_fila_19_colunas.csv").open(
        newline="", encoding="utf-8"
    ) as arquivo:
        cabecalho, *dados = list(csv.reader(arquivo))
    ordem = list(range(len(cabecalho)))
    if colunas_reordenadas:
        ordem.reverse()
    nomes = [cabecalho[i].upper() if cabecalho_maiusculas else cabecalho[i] for i in ordem]
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=delimitador, lineterminator="\r\n" if crlf else "\n")
    writer.writerow(nomes)
    valores: list[str] = []
    for linha in dados:
        campos = [linha[i] for i in ordem]
        writer.writerow(campos)
        valores.extend(campo for campo in campos if campo)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_bytes((b"\xef\xbb\xbf" if bom else b"") + buffer.getvalue().encode("utf-8"))
    return valores
