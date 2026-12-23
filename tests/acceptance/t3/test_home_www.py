"""Steps de `home_www.feature` (spec 03 R12, decisão do dono de 2026-12-23).

Os `Dado`, `Quando` e `Então` comuns (empresa, sites, DNS, vínculo, página não buscada) vêm do
`conftest.py` da T3. Este arquivo só liga o `.feature` aos seus cenários.
"""

from __future__ import annotations

from pytest_bdd import scenarios

scenarios("t3/home_www.feature")
