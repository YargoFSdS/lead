"""Telefone (spec 04 R23; plano, desenho interno).

Não decide se o número é válido como linha: isso é da T6.
"""

from __future__ import annotations

import re
from urllib.parse import unquote

import phonenumbers

from app.core.normalize import normalize_phone_br

# Trechos que não são telefone (R23). Trocados por espaço de mesmo comprimento,
# para que os offsets de `find_phones` continuem valendo no texto original.
_NAO_TELEFONE = (
    re.compile(r"\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}"),  # CNPJ
    re.compile(r"\d{3}\.?\d{3}\.?\d{3}-?\d{2}"),  # CPF
    # CEP com bordas de dígito: sem elas, "98888-0101" (celular) perderia "98888-010".
    re.compile(r"(?<!\d)\d{5}-\d{3}(?!\d)"),  # CEP
    re.compile(r"\d{1,2}/\d{1,2}/\d{2,4}"),  # datas
    re.compile(r"R\$\s?[\d.,]+"),  # valores monetários
    re.compile(r"\d{12,}"),  # sequências longas sem separador
)

_PREFIXO_TEL = "tel:"


def _so_brasil(raw: str) -> str | None:
    e164 = normalize_phone_br(raw)
    if e164 is None or not e164.startswith("+55"):
        return None
    return e164


def mask_non_phones(text: str) -> str:
    for padrao in _NAO_TELEFONE:
        text = padrao.sub(lambda m: " " * len(m.group()), text)
    return text


def find_phones(text: str) -> list[tuple[str, str, int, int]]:
    """Devolve (e164, texto cru, início, fim)."""
    limpo = mask_non_phones(text)
    achados: list[tuple[str, str, int, int]] = []
    for match in phonenumbers.PhoneNumberMatcher(limpo, "BR"):
        e164 = _so_brasil(match.raw_string)
        if e164 is not None:
            achados.append((e164, text[match.start : match.end], match.start, match.end))
    return achados


def parse_tel(href: str) -> str | None:
    valor = href.strip()
    if valor[: len(_PREFIXO_TEL)].lower() != _PREFIXO_TEL:
        return None
    bruto = unquote(valor[len(_PREFIXO_TEL) :].split(";", 1)[0]).strip()
    if not bruto:
        return None
    return _so_brasil(bruto)
