"""Registro de sites de teste no `FakePageFetcher` (spec 03 §7; plano T3-02)."""

from __future__ import annotations

from pathlib import Path

from app.providers.fakes import FakePageFetcher

SITES_DIR = Path(__file__).parent / "sites"
PAGES = (("home.html", "/"), ("contato.html", "/contato"), ("sobre.html", "/sobre"))
PAGES = (*PAGES, ("privacidade.html", "/privacidade"))
NEEDS_JS_FIXTURE = "precisa_js"


def register_site(
    fetcher: FakePageFetcher,
    host: str,
    fixture: str,
    *,
    scheme: str = "https",
    root: Path = SITES_DIR,
) -> None:
    """Registra as páginas de `<root>/<fixture>/` sob `<scheme>://<host>/`, trocando `{{host}}`."""
    folder = root / fixture
    if not (folder / "home.html").is_file():
        raise FileNotFoundError(f"fixture de site sem home.html: {fixture}")
    for filename, path in PAGES:
        arquivo = folder / filename
        if not arquivo.is_file():
            continue
        html = arquivo.read_text(encoding="utf-8").replace("{{host}}", host)
        fetcher.add_html(f"{scheme}://{host}{path}", html, needs_js=fixture == NEEDS_JS_FIXTURE)
