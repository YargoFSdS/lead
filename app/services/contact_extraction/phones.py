"""Telefone (spec 04 R23; plano, desenho interno).

Não decide se o número é válido como linha: isso é da T6.
"""

from __future__ import annotations


def mask_non_phones(text: str) -> str:
    raise NotImplementedError("T4: mask_non_phones")


def find_phones(text: str) -> list[tuple[str, str, int, int]]:
    """Devolve (e164, texto cru, início, fim)."""
    raise NotImplementedError("T4: find_phones")


def parse_tel(href: str) -> str | None:
    raise NotImplementedError("T4: parse_tel")
