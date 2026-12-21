"""Normalizadores puros do projeto (spec 00, §5.1.6). Esta parte: CNPJ (R1, R2)."""

from __future__ import annotations

import re
from typing import Literal

CnpjReason = Literal["CNPJ_FORMAT", "CNPJ_REPEATED", "CNPJ_CHECK_DIGIT"]

_CNPJ_RE = re.compile(r"^[0-9A-Z]{12}[0-9]{2}$")
_CNPJ_STRIP = str.maketrans("", "", "./- ")
_WEIGHTS_1 = (5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)
_WEIGHTS_2 = (6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)


class CnpjError(ValueError):
    """CNPJ recusado; a mensagem é só o código, nunca o valor."""

    reason: CnpjReason

    def __init__(self, reason: CnpjReason) -> None:
        super().__init__(reason)
        self.reason = reason


def _digit(values: list[int], weights: tuple[int, ...]) -> int:
    remainder = sum(v * w for v, w in zip(values, weights, strict=True)) % 11
    return 0 if remainder < 2 else 11 - remainder


def cnpj_check_digits(base12: str) -> str:
    values = [ord(c) - 48 for c in base12]
    first = _digit(values, _WEIGHTS_1)
    second = _digit([*values, first], _WEIGHTS_2)
    return f"{first}{second}"


def normalize_cnpj(raw: str) -> str:
    value = raw.strip().translate(_CNPJ_STRIP).upper()
    if not _CNPJ_RE.match(value):
        raise CnpjError("CNPJ_FORMAT")
    if len(set(value)) == 1:
        raise CnpjError("CNPJ_REPEATED")
    if cnpj_check_digits(value[:12]) != value[12:]:
        raise CnpjError("CNPJ_CHECK_DIGIT")
    return value


def is_valid_cnpj(raw: str) -> bool:
    try:
        normalize_cnpj(raw)
    except CnpjError:
        return False
    return True


def _require_14(cnpj: str) -> None:
    if len(cnpj) != 14:
        raise ValueError("CNPJ deve ter 14 caracteres")


def cnpj_root(cnpj: str) -> str:
    _require_14(cnpj)
    return cnpj[:8]


def cnpj_is_head(cnpj: str) -> bool:
    _require_14(cnpj)
    return cnpj[8:12] == "0001"


def format_cnpj(cnpj: str) -> str:
    _require_14(cnpj)
    return f"{cnpj[:2]}.{cnpj[2:5]}.{cnpj[5:8]}/{cnpj[8:12]}-{cnpj[12:]}"
