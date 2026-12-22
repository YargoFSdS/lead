"""Importação de empresas por CSV (spec 01, R1 a R4 e R11 a R16): cenários ativados em T1-01."""

from __future__ import annotations

from pytest_bdd import scenarios

scenarios("t1/importacao_empresas.feature")
