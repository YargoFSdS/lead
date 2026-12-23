"""Gerador das listas do RadarLead para os testes da T2 (spec 02 Parte I, I.9). Dados fictícios."""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable, Mapping
from pathlib import Path

# Os 34 títulos do CSV do RadarLead, nesta ordem (docs/provider-contracts.md).
RADARLEAD_HEADER: tuple[str, ...] = (
    "id",
    "UF",
    "Município",
    "Bairro",
    "Nome",
    "Porte",
    "MEI?",
    "Estado",
    "Via/Origem",
    "Prova",
    "Telefone",
    "Tipo Tel",
    "Telefone 2",
    "WhatsApp",
    "Estado WhatsApp",
    "E-mail",
    "Tipo E-mail",
    "Site",
    "CNPJ no Site?",
    "Instagram",
    "Facebook",
    "Outras Redes",
    "App Setor",
    "URL App Setor",
    "Unidades/Rede",
    "Parceiros Endereço",
    "Qtd Sócios",
    "Endereço Completo",
    "CEP",
    "CNPJ",
    "Razão Social",
    "Data Abertura",
    "Fonte",
    "Atualizado Em",
)
MARKER = "NAO-LER"
BOM = "\ufeff"
_VIA_PADRAO = "principal (porta1_receita)"


def _alnum(cnpj: str) -> str:
    return "".join(ch for ch in cnpj if ch.isascii() and ch.isalnum())


def _cell(header: tuple[str, ...], lead: Mapping[str, str], coluna: str) -> str:
    if coluna in lead and not (coluna == "id" and lead[coluna] == ""):
        return lead[coluna]
    if coluna == "id":
        return _alnum(lead.get("CNPJ", ""))
    if coluna == "Estado":
        return "confirmado"
    if coluna == "Via/Origem":
        return _VIA_PADRAO
    if coluna in {"E-mail", "CNPJ"}:
        return ""
    return MARKER


def _render(rows: Iterable[list[str]], delimiter: str = ",") -> str:
    buf = io.StringIO(newline="")
    writer = csv.writer(buf, delimiter=delimiter, lineterminator="\r\n")
    writer.writerows(rows)
    return buf.getvalue()


def write_radarlead_csv(
    path: Path,
    leads: Iterable[Mapping[str, str]],
    *,
    header: tuple[str, ...] = RADARLEAD_HEADER,
    delimiter: str = ",",
) -> list[str]:
    """Grava uma lista no formato do RadarLead; devolve os valores de célula não vazios."""
    linhas: list[list[str]] = [list(header)]
    valores: list[str] = []
    for lead in leads:
        linha = [_cell(header, lead, coluna) for coluna in header]
        linhas.append(linha)
        valores.extend(v for v in linha if v)
    path.write_bytes((BOM + _render(linhas, delimiter)).encode("utf-8"))
    return valores


def write_generic_csv(path: Path, cnpjs: Iterable[str]) -> list[str]:
    """Grava um CSV genérico (sem a assinatura do RadarLead); devolve os valores não vazios."""
    linhas: list[list[str]] = [["cnpj", "razao_social"]]
    valores: list[str] = []
    for cnpj in cnpjs:
        linha = [cnpj, "Exemplo Ltda"]
        linhas.append(linha)
        valores.extend(linha)
    path.write_text(_render(linhas), encoding="utf-8")
    return valores
