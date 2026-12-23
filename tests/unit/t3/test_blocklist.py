"""Blocklist de domínios (spec 03, R25; §8 test_blocklist.py)."""

from pathlib import Path

import pytest

from app.services.domain_discovery.blocklist import (
    BlockCategory,
    Blocklist,
    load_blocklist,
)


def test_subdominio_de_rede_social_e_categoria_social(tmp_path: Path) -> None:
    arquivo = tmp_path / "blocklist.txt"
    arquivo.write_text("rede-social.example SOCIAL\n", encoding="utf-8")
    lista = load_blocklist(arquivo)

    assert lista.category_of("www.rede-social.example") is BlockCategory.SOCIAL
    assert lista.category_of("sub.rede-social.example") is BlockCategory.SOCIAL


def test_dominio_ausente_nao_tem_categoria() -> None:
    lista = Blocklist({"rede-social.example": BlockCategory.SOCIAL})

    assert lista.category_of("exemplo.example") is None


def test_fqdn_invalido_nao_tem_categoria() -> None:
    lista = Blocklist({"rede-social.example": BlockCategory.SOCIAL})

    assert lista.category_of("") is None
    assert lista.category_of("127.0.0.1") is None
    assert lista.category_of("nao e um dominio") is None


def test_arquivo_com_comentario_linha_em_branco_e_espacos_e_lido(tmp_path: Path) -> None:
    arquivo = tmp_path / "blocklist.txt"
    arquivo.write_text(
        "# comentário\n\n   agregador.example    AGGREGATOR   \nloja.example MARKETPLACE\n",
        encoding="utf-8",
    )
    lista = load_blocklist(arquivo)

    assert lista.category_of("agregador.example") is BlockCategory.AGGREGATOR
    assert lista.category_of("loja.example") is BlockCategory.MARKETPLACE


def test_categoria_desconhecida_levanta_com_numero_da_linha(tmp_path: Path) -> None:
    arquivo = tmp_path / "blocklist.txt"
    arquivo.write_text("# ok\nloja.example MARKETPLACE\nx.example INVENTADA\n", encoding="utf-8")

    with pytest.raises(ValueError, match="linha 3"):
        load_blocklist(arquivo)


def test_linha_com_uma_coluna_levanta_com_numero_da_linha(tmp_path: Path) -> None:
    arquivo = tmp_path / "blocklist.txt"
    arquivo.write_text("solto.example\n", encoding="utf-8")

    with pytest.raises(ValueError, match="linha 1"):
        load_blocklist(arquivo)


def test_entrada_repetida_levanta_com_numero_da_linha(tmp_path: Path) -> None:
    arquivo = tmp_path / "blocklist.txt"
    arquivo.write_text("loja.example MARKETPLACE\n\nloja.example OTHER\n", encoding="utf-8")

    with pytest.raises(ValueError, match="linha 3"):
        load_blocklist(arquivo)


def test_arquivo_real_carrega_com_37_entradas_sem_repeticao() -> None:
    caminho = Path(__file__).resolve().parents[3] / (
        "app/services/domain_discovery/data/domain_blocklist.txt"
    )
    entradas = [
        linha.split()
        for linha in caminho.read_text(encoding="utf-8").splitlines()
        if linha.strip() and not linha.lstrip().startswith("#")
    ]
    dominios = [dominio for dominio, _ in entradas]

    assert len(entradas) == 37
    assert len(dominios) == len(set(dominios))

    lista = load_blocklist()
    assert lista.category_of("www.cnpj.biz") is BlockCategory.AGGREGATOR
    assert lista.category_of("sub.wixsite.com") is BlockCategory.HOSTING
    assert lista.category_of("x.com") is BlockCategory.SOCIAL
