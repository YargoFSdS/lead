"""Limpeza de texto e UF da importação (spec 01 §5 text.py; R6). Funções puras."""

from __future__ import annotations

import unicodedata

# Siglas das 27 unidades federativas (IBGE). Literal fixo: não há dependência externa.
UFS: frozenset[str] = frozenset(
    {
        "AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA", "MT", "MS", "MG",
        "PA", "PB", "PR", "PE", "PI", "RJ", "RN", "RS", "RO", "RR", "SC", "SP", "SE", "TO",
    }
)  # fmt: skip

# Separadores soltos que são aparados nas pontas (R6).
_EDGE_SEPARATORS = " -/,:"


def clean_text(raw: str | None, *, max_len: int = 255) -> tuple[str | None, bool]:
    """Devolve (valor limpo ou None, se truncou). Caixa preservada."""
    if raw is None:
        return None, False
    nfc = unicodedata.normalize("NFC", raw)
    # Controles (tabulação, quebra de linha etc.) viram espaço; formatação invisível (Cf: U+200B,
    # U+202E, U+FEFF...) some sem deixar espaço, para não separar dígitos nem esconder texto.
    without_controls = "".join(_cleaned_char(ch) for ch in nfc if unicodedata.category(ch) != "Cf")
    collapsed = " ".join(without_controls.split())
    trimmed = collapsed.strip(_EDGE_SEPARATORS)
    if not trimmed:
        return None, False
    if len(trimmed) > max_len:
        return trimmed[:max_len], True
    return trimmed, False


def _cleaned_char(char: str) -> str:
    return " " if unicodedata.category(char) == "Cc" else char


def normalize_uf(raw: str | None) -> str | None:
    """Devolve a sigla em maiúsculas se for uma das 27 UFs; senão None."""
    if raw is None:
        return None
    code = raw.strip().upper()
    return code if code in UFS else None
