"""Geração de arquivos CSV dos cenários da T1 (funções auxiliares, sem steps)."""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Mapping, Sequence
from pathlib import Path

from tests.fixtures.cnpj import CnpjFactory, format_cnpj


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


_RADARLEAD_CABECALHO = _FIXTURES_T1 / "radarlead" / "cabecalho_real.csv"
_BOM_UTF8 = b"\xef\xbb\xbf"
# R22: as 11 colunas lidas, menos `Estado` (que tem padrão próprio); todas vazias se não citadas
_RADARLEAD_R22_SEM_ESTADO = frozenset(
    {
        "CNPJ",
        "Razão Social",
        "Nome",
        "Município",
        "UF",
        "Site",
        "E-mail",
        "Telefone",
        "Telefone 2",
        "WhatsApp",
    }
)


def _valor_radarlead(lead: Mapping[str, str], coluna: str) -> str:
    """Valor de uma célula do RadarLead: o citado, ou o padrão da coluna (ver T1-05)."""
    citado = lead.get(coluna)
    if citado is not None:  # citado, ainda que vazio: vale o que o cenário escreveu
        return citado
    if coluna == "id":
        # id é o CNPJ sem máscara (ou vazio em lead sem CNPJ)
        return re.sub(r"[^A-Za-z0-9]", "", lead.get("CNPJ", ""))
    if coluna == "Estado":
        return "confirmado"
    if coluna == "Via/Origem":
        return "principal (porta1_receita)"
    if coluna in _RADARLEAD_R22_SEM_ESTADO:
        return ""
    return "NAO-LER"


def escreve_radarlead(
    caminho: Path,
    leads: Sequence[Mapping[str, str]],
    *,
    sem_coluna: str | None = None,
) -> list[str]:
    """Grava uma lista do RadarLead (cabeçalho real, BOM, CRLF); devolve as células não vazias.

    As chaves de `leads` são os títulos reais das colunas. `sem_coluna` tira essa coluna do
    cabeçalho e de todas as linhas.
    """
    with _RADARLEAD_CABECALHO.open(newline="", encoding="utf-8-sig") as arquivo:
        cabecalho = next(csv.reader(arquivo))
    colunas = [coluna for coluna in cabecalho if coluna != sem_coluna]
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(colunas)
    valores: list[str] = []
    for lead in leads:
        campos = [_valor_radarlead(lead, coluna) for coluna in colunas]
        writer.writerow(campos)
        valores.extend(campo for campo in campos if campo)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_bytes(_BOM_UTF8 + buffer.getvalue().encode("utf-8"))
    return valores


def leads_ficticios(cnpj_factory: CnpjFactory, n: int, inicio: int = 1) -> list[dict[str, str]]:
    """`n` leads fictícios de CNPJ válido (máscara do RadarLead); `i` vai de `inicio` em diante."""
    return [
        {
            "CNPJ": format_cnpj(cnpj_factory.numeric()),
            "Razão Social": f"Empresa Exemplo {i} Ltda",
            "Nome": f"Exemplo {i}",
            "Município": "Cidade Exemplo",
            "UF": "SC",
            "E-mail": f"contato{i}@empresa{i}.example",
            "Telefone": f"(48) 3000-{i:04d}",
        }
        for i in range(inicio, inicio + n)
    ]
