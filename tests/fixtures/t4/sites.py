"""Mapa de caminhos das fixtures de site da T4 (spec 04 §9; plano T4-19)."""

from __future__ import annotations

import re
from pathlib import Path

_PAGINA_NUMERADA = re.compile(r"p(\d+)")


def rotas_do_site(directory: Path) -> dict[str, str]:
    """Caminho servido → HTML, para cada `*.html` da pasta.

    `home.html` vira `/`; `pNN.html` vira `/p/NN`; os demais viram `/<nome sem extensão>`.
    """
    return {
        _caminho(arquivo.stem): arquivo.read_text(encoding="utf-8")
        for arquivo in sorted(directory.glob("*.html"))
    }


def _caminho(nome: str) -> str:
    if nome == "home":
        return "/"
    numerada = _PAGINA_NUMERADA.fullmatch(nome)
    if numerada is not None:
        return f"/p/{numerada.group(1)}"
    return f"/{nome}"
