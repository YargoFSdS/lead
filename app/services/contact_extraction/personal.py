"""E-mail com cara de pessoa física (spec 04 R24, ADR-0005; plano, desenho interno).

A decisão é da T4 e não descarta nada: a função só marca. As listas de nomes ficam em `data/`.
"""

from __future__ import annotations


def looks_personal(local_part: str, *, site_fqdn: str) -> bool:
    raise NotImplementedError("T4: looks_personal")
