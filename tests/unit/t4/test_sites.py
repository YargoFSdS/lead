"""Mapa de caminhos das fixtures de site (spec 04 §9; plano T4-19)."""

from __future__ import annotations

from pathlib import Path

from tests.fixtures.t4.sites import rotas_do_site


def test_home_contato_e_pagina_numerada_viram_caminhos_do_site(tmp_path: Path) -> None:
    (tmp_path / "home.html").write_text("<html>home</html>", encoding="utf-8")
    (tmp_path / "contato.html").write_text("<html>contato</html>", encoding="utf-8")
    (tmp_path / "p17.html").write_text("<html>p17</html>", encoding="utf-8")

    rotas = rotas_do_site(tmp_path)

    assert set(rotas) == {"/", "/contato", "/p/17"}
    assert rotas["/contato"] == "<html>contato</html>"
