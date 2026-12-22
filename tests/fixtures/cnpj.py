"""Gerador de CNPJ de teste (spec 00, §9.3), independente de `app.core.normalize`."""

from __future__ import annotations

import random

VALID_NUMERIC_HEAD = "11222333000181"
VALID_NUMERIC_BRANCH = "11222333000262"
VALID_ALNUM = "12ABC34501DE35"
VALID_ALNUM_HEAD = "AB12CD34000184"
RESERVED_ROOTS = frozenset({"11222333", "12ABC345", "AB12CD34", "ZZ99XX88"})

_DIGITS = "0123456789"
_ALNUM = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_W1 = (5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)
_W2 = (6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)


def _dv(values: list[int], weights: tuple[int, ...]) -> int:
    rest = sum(v * w for v, w in zip(values, weights, strict=True)) % 11
    return 0 if rest < 2 else 11 - rest


def check_digits(base12: str) -> str:
    values = [ord(c) - 48 for c in base12]
    first = _dv(values, _W1)
    return f"{first}{_dv([*values, first], _W2)}"


def format_cnpj(cnpj: str) -> str:
    return f"{cnpj[:2]}.{cnpj[2:5]}.{cnpj[5:8]}/{cnpj[8:12]}-{cnpj[12:]}"


class CnpjFactory:
    def __init__(self, seed: int = 20261221) -> None:
        self._rng = random.Random(seed)
        self._used_roots: set[str] = set()

    def _root(self, alphabet: str, *, need_letter: bool) -> str:
        while True:
            chars = [self._rng.choice(alphabet) for _ in range(8)]
            if need_letter:
                chars[self._rng.randrange(8)] = self._rng.choice(_LETTERS)
            root = "".join(chars)
            if root in RESERVED_ROOTS or root in self._used_roots or len(set(root)) == 1:
                continue
            self._used_roots.add(root)
            return root

    def _build(self, root: str, order: str) -> str:
        base = root + order
        return base + check_digits(base)

    def numeric(self, *, root: str | None = None, order: str = "0001") -> str:
        return self._build(root or self._root(_DIGITS, need_letter=False), order)

    def alphanumeric(self, *, root: str | None = None, order: str = "0001") -> str:
        return self._build(root or self._root(_ALNUM, need_letter=True), order)

    def branch_of(self, cnpj: str, order: str = "0002") -> str:
        return self._build(cnpj[:8], order)

    def invalid_check_digit(self) -> str:
        valid = self.numeric()
        first, second = valid[12], valid[13]
        wrong = str((int(second) + 1) % 10)
        return valid[:12] + first + wrong
