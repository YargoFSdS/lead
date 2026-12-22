"""Texto visível e blocos de texto (spec 04 R26, R27; plano, desenho interno).

Usa o parser lexbor (`selectolax.lexbor`); o módulo `selectolax.parser` da versão instalada
levanta ImportError de propósito.
"""

from __future__ import annotations

from selectolax.lexbor import LexborHTMLParser, LexborNode


def parse(html: str) -> LexborHTMLParser:
    raise NotImplementedError("T4: parse")


def is_hidden(node: LexborNode) -> bool:
    raise NotImplementedError("T4: is_hidden")


def prune_hidden(tree: LexborHTMLParser) -> None:
    raise NotImplementedError("T4: prune_hidden")


def collapse(text: str) -> str:
    raise NotImplementedError("T4: collapse")


def visible_text(html: str) -> str:
    raise NotImplementedError("T4: visible_text")


def block_text(node: LexborNode) -> str:
    raise NotImplementedError("T4: block_text")
