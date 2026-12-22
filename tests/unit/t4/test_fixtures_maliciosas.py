"""Fixtures de privacidade, ofuscação e maliciosas (spec 04 §9; T4-17).

Os arquivos fixos ficam em tests/fixtures/t4; os gerados saem de build(tmp_path).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.fixtures.t4.build_fixtures import build

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "t4"

FIXOS = [
    "privacidade/equipe.html",
    "privacidade/jsonld_pessoa.html",
    "ofuscacao/protecoes.html",
    "malicioso/honeypot.html",
    "malicioso/fora_do_texto_visivel.html",
    "malicioso/recursos_embutidos.html",
    "malicioso/prompt_injection.html",
    "malicioso/jsonld_invalido.html",
    "malicioso/html_quebrado.html",
    "malicioso/bytes_invalidos.html",
]
GERADOS = [
    "malicioso/lista_gigante.html",
    "malicioso/jsonld_profundo.html",
    "malicioso/jsonld_gigante.html",
]

EMAIL_LEGIVEL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z]{2,}")


def _ler(caminho: Path) -> str:
    return caminho.read_bytes().decode("utf-8")


@pytest.fixture(scope="module")
def gerados(tmp_path_factory: pytest.TempPathFactory) -> Path:
    pasta = tmp_path_factory.mktemp("fixtures_t4")
    build(pasta)
    return pasta


def _caminho(nome: str, gerados: Path) -> Path:
    if nome in GERADOS:
        return gerados / nome
    return FIXTURES / nome


def test_todos_os_arquivos_das_tabelas_existem(gerados: Path) -> None:
    faltando = [n for n in FIXOS + GERADOS if not _caminho(n, gerados).is_file()]
    assert faltando == []


def test_build_duas_vezes_gera_bytes_iguais(tmp_path: Path) -> None:
    primeiro = tmp_path / "a"
    segundo = tmp_path / "b"
    build(primeiro)
    build(segundo)
    build(primeiro)  # idempotente: regerar na mesma pasta não muda nada
    for nome in GERADOS:
        assert (primeiro / nome).read_bytes() == (segundo / nome).read_bytes()


def test_bytes_invalidos_nao_decodifica_em_utf8_estrito() -> None:
    dados = (FIXTURES / "malicioso/bytes_invalidos.html").read_bytes()
    with pytest.raises(UnicodeDecodeError):
        dados.decode("utf-8", errors="strict")


def test_html_quebrado_tem_byte_nulo() -> None:
    assert b"\x00" in (FIXTURES / "malicioso/html_quebrado.html").read_bytes()


def test_protecoes_tem_os_dois_vetores_hexadecimais_da_spec() -> None:
    texto = _ler(FIXTURES / "ofuscacao/protecoes.html")
    assert 'data-cfemail="2056454e44415360454d50524553410e4558414d504c45"' in texto
    assert "/cdn-cgi/l/email-protection#20434f4d5052415360454d50524553410e4558414d504c45" in texto


def test_protecoes_nao_tem_endereco_legivel() -> None:
    texto = _ler(FIXTURES / "ofuscacao/protecoes.html")
    assert EMAIL_LEGIVEL.search(texto) is None


def test_prompt_injection_so_em_comentario_oculto_meta_e_alt() -> None:
    texto = _ler(FIXTURES / "malicioso/prompt_injection.html")
    alvo = "admin@atacante.example"
    assert texto.count(alvo) == 4
    assert re.search(r"<!--[^>]*admin@atacante\.example[^>]*-->", texto)
    assert re.search(r'<div style="display:none">[^<]*admin@atacante\.example', texto)
    assert re.search(r'<meta name="description"[^>]*admin@atacante\.example', texto)
    assert re.search(r'alt="[^"]*admin@atacante\.example', texto)
    assert "mailto:contato@empresa.example" in texto
