"""Gera as fixtures grandes da T4 (spec 04 §9). Determinístico e idempotente.

Grava em `directory/malicioso/`: `lista_gigante.html`, `jsonld_profundo.html` e
`jsonld_gigante.html`. Os demais arquivos de tests/fixtures/t4 são fixos no repositório.
"""

from __future__ import annotations

from pathlib import Path

PROFUNDIDADE_JSONLD = 5_000
TAMANHO_JSONLD_GIGANTE = 400 * 1024
TOTAL_EMAILS_LISTA = 5_000
TOTAL_TELEFONES_LISTA = 5_000

_INICIO = (
    '<!doctype html>\n<html lang="pt-BR">\n<head>\n<meta charset="utf-8">\n'
    "<title>{titulo}</title>\n</head>\n<body>\n"
)
_FIM = (
    '<p>Contato: <a href="mailto:contato@empresa.example">'
    "contato@empresa.example</a></p>\n</body>\n</html>\n"
)


def _pagina(titulo: str, corpo: str) -> str:
    return _INICIO.format(titulo=titulo) + corpo + _FIM


def _telefone(i: int) -> str:
    digitos = f"{31_000_000 + i:08d}"
    return f"(21) {digitos[:4]}-{digitos[4:]}"


def _lista_gigante() -> str:
    emails = "".join(f"<p>setor{i:04d}@empresa.example</p>\n" for i in range(TOTAL_EMAILS_LISTA))
    telefones = "".join(f"<p>Telefone: {_telefone(i)}</p>\n" for i in range(TOTAL_TELEFONES_LISTA))
    return _pagina("Lista gigante de contatos", emails + telefones)


def _jsonld_profundo() -> str:
    aninhado = (
        '{"@context":"https://schema.org","@type":"Organization","aninhado":'
        + '{"n":' * PROFUNDIDADE_JSONLD
        + "1"
        + "}" * PROFUNDIDADE_JSONLD
        + "}"
    )
    corpo = f'<script type="application/ld+json">{aninhado}</script>\n'
    return _pagina("JSON-LD profundo", corpo)


def _jsonld_gigante() -> str:
    itens: list[str] = []
    tamanho = 0
    i = 0
    while tamanho < TAMANHO_JSONLD_GIGANTE:
        item = f'{{"@type":"ContactPoint","email":"gigante{i:05d}@empresa.example"}}'
        itens.append(item)
        tamanho += len(item) + 1
        i += 1
    bloco = (
        '{"@context":"https://schema.org","@type":"Organization","member":['
        + ",".join(itens)
        + "]}"
    )
    corpo = f'<script type="application/ld+json">{bloco}</script>\n'
    return _pagina("JSON-LD gigante", corpo)


def build(directory: Path) -> None:
    pasta = directory / "malicioso"
    pasta.mkdir(parents=True, exist_ok=True)
    geradas = {
        "lista_gigante.html": _lista_gigante(),
        "jsonld_profundo.html": _jsonld_profundo(),
        "jsonld_gigante.html": _jsonld_gigante(),
    }
    for nome, texto in geradas.items():
        (pasta / nome).write_bytes(texto.encode("utf-8"))
