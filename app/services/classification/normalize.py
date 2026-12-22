"""Normalização da parte local e do texto de contexto (spec 05, §6.1 R1). Funções puras."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

CONTEXT_WINDOW: int = 80

_LOCAL_SEPARATORS = re.compile(r"[._-]")
_DIGITS = "0123456789"


@dataclass(frozen=True, slots=True)
class LocalPart:
    tokens: tuple[str, ...]
    compact: str


@dataclass(frozen=True, slots=True)
class FoldedText:
    cased: str
    lowered: str


def strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def normalize_local(value: str) -> LocalPart:
    local = value.rsplit("@", 1)[0]
    folded = strip_accents(local.lower()).split("+", 1)[0]
    tokens = tuple(
        token for part in _LOCAL_SEPARATORS.split(folded) if (token := part.strip(_DIGITS))
    )
    return LocalPart(tokens=tokens, compact="".join(tokens))


def _fold(text: str) -> FoldedText:
    cased = " ".join(strip_accents(text).split())
    lowered = "".join(char.lower() if len(char.lower()) == 1 else char for char in cased)
    return FoldedText(cased=cased, lowered=lowered)


def fold_context(context: str) -> FoldedText:
    return _fold(context[-CONTEXT_WINDOW:])


def fold_hint(hint: str | None) -> FoldedText:
    if hint is None:
        return FoldedText(cased="", lowered="")
    return _fold(hint[:CONTEXT_WINDOW])
