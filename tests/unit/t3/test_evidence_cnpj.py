"""Extração e classificação de CNPJ na página (spec 03, R15, §8 test_evidence.py)."""

import pytest

from app.services.domain_discovery.evidence import classify_cnpjs, extract_cnpjs

EXATO = "11222333000181"
MESMA_RAIZ = "11222333000262"
OUTRA_RAIZ = "22333444000181"


def test_cnpj_formatado_com_rotulo_e_encontrado() -> None:
    assert extract_cnpjs("CNPJ: 11.222.333/0001-81") == ["11222333000181"]


def test_cnpj_so_com_14_digitos_e_encontrado() -> None:
    assert extract_cnpjs("11222333000181") == ["11222333000181"]


@pytest.mark.parametrize("texto", ["12.ABC.345/0001-88", "12.abc.345/0001-88"])
def test_cnpj_alfanumerico_e_normalizado_em_maiusculas(texto: str) -> None:
    assert extract_cnpjs(texto) == ["12ABC345000188"]


def test_digito_verificador_errado_nao_entra() -> None:
    assert extract_cnpjs("11.222.333/0001-82") == []


def test_quinze_digitos_seguidos_nao_entram() -> None:
    assert extract_cnpjs("112223330001810") == []


def test_cnpj_repetido_tres_vezes_aparece_uma_vez() -> None:
    texto = "11.222.333/0001-81 e depois 11222333000181 e de novo 11.222.333/0001-81"
    assert extract_cnpjs(texto) == ["11222333000181"]


@pytest.mark.parametrize(
    "texto",
    [
        "CNPJ11222333000181",
        "11222333000181A",
        "A11222333000181",
        "11.222.333/0001-81A",
        "A11.222.333/0001-81",
    ],
)
def test_letra_colada_antes_ou_depois_nao_entra(texto: str) -> None:
    assert extract_cnpjs(texto) == []


def test_cnpjs_saem_na_ordem_de_aparicao() -> None:
    texto = "primeiro 22.333.444/0001-81 depois 11.222.333/0001-81"
    assert extract_cnpjs(texto) == ["22333444000181", "11222333000181"]


def test_classifica_exato() -> None:
    achado = classify_cnpjs([EXATO], EXATO)
    assert achado.exact is True
    assert achado.same_root is False
    assert achado.other_root is False
    assert achado.distinct_roots == 1


def test_classifica_mesma_raiz() -> None:
    achado = classify_cnpjs([MESMA_RAIZ], EXATO)
    assert achado.exact is False
    assert achado.same_root is True
    assert achado.other_root is False
    assert achado.distinct_roots == 1


def test_classifica_so_outra_raiz() -> None:
    achado = classify_cnpjs([OUTRA_RAIZ], EXATO)
    assert achado.exact is False
    assert achado.same_root is False
    assert achado.other_root is True
    assert achado.distinct_roots == 1


def test_classifica_exato_mais_outra_raiz_conta_duas_raizes() -> None:
    achado = classify_cnpjs([EXATO, MESMA_RAIZ, OUTRA_RAIZ], EXATO)
    assert achado.exact is True
    assert achado.same_root is True
    assert achado.other_root is True
    assert achado.distinct_roots == 2


def test_classifica_vazio() -> None:
    achado = classify_cnpjs([], EXATO)
    assert achado.exact is False
    assert achado.same_root is False
    assert achado.other_root is False
    assert achado.distinct_roots == 0
