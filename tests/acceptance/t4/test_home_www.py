"""Cenários de `home_www.feature` (spec 04 R19; decisão do dono, 2026-12-23).

Os passos de preparação ficam em `conftest.py`, e a ação e as verificações do crawl são os
passos comuns de `conftest.py` (usados também por `robots_e_crawl`).
"""

from __future__ import annotations

from pytest_bdd import scenarios

scenarios("t4/home_www.feature")
