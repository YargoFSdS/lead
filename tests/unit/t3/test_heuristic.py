"""Heurística de nomes (spec 03, R8–R10; §8 test_heuristic.py)."""

import re

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.services.domain_discovery.constants import HEURISTIC_TLDS
from app.services.domain_discovery.heuristic import (
    generate_candidates,
    generate_labels,
    normalize_name,
    sanitize_name,
    strip_legal_suffixes,
)

LABEL_RE = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?$")
ELEVEN_DIGITS_RE = re.compile(r"\d{11}")


def test_normaliza_nome_com_acento_pontuacao_e_e_comercial() -> None:
    assert normalize_name("Padaria São João & Cia. Ltda.") == [
        "padaria",
        "sao",
        "joao",
        "e",
        "cia",
        "ltda",
    ]


@pytest.mark.parametrize("raw", ["Fulano de Tal 12345678909", "Fulano de Tal 123.456.789-09"])
def test_cpf_sai_do_nome_formatado_ou_nao(raw: str) -> None:
    assert normalize_name(raw) == ["fulano", "de", "tal"]


def test_token_so_de_digitos_some() -> None:
    assert normalize_name("Loja 2 Filial 3") == ["loja", "filial"]


@pytest.mark.parametrize(
    "raw",
    [
        "Exemplo Ltda",
        "Exemplo ME",
        "Exemplo EIRELI",
        "Exemplo S.A.",
        "Exemplo S/A",
        "Exemplo Ltda ME",
        "Exemplo EPP",
    ],
)
def test_sufixo_societario_sai_do_fim(raw: str) -> None:
    assert strip_legal_suffixes(normalize_name(raw)) == ["exemplo"]


def test_sufixo_so_no_fim() -> None:
    assert strip_legal_suffixes(["me", "leva", "transportes", "ltda"]) == [
        "me",
        "leva",
        "transportes",
    ]


def test_rotulos_da_padaria_na_ordem_da_spec() -> None:
    assert generate_labels("Padaria Boa Vista", "Padaria Boa Vista Comércio de Alimentos Ltda") == [
        "padariaboavista",
        "boavista",
        "padaria-boa-vista",
        "padariaboavistacomercioalimentos",
        "padaria-boa-vista-comercio-alimentos",
    ]


def test_sem_fantasia_so_razao_social() -> None:
    assert generate_labels(None, "Zzfictícia Teste Ltda") == [
        "zzficticiateste",
        "zzficticia-teste",
    ]


def test_primeiro_caso_da_spec_com_limite_seis_e_tlds_padrao() -> None:
    assert generate_candidates(
        "Padaria Boa Vista",
        "Padaria Boa Vista Comércio de Alimentos Ltda",
        tlds=HEURISTIC_TLDS,
        limit=6,
    ) == [
        "padariaboavista.com.br",
        "padariaboavista.com",
        "boavista.com.br",
        "boavista.com",
        "padaria-boa-vista.com.br",
        "padaria-boa-vista.com",
    ]


def test_limite_zero_devolve_lista_vazia() -> None:
    assert (
        generate_candidates(
            "Padaria Boa Vista",
            "Padaria Boa Vista Comércio de Alimentos Ltda",
            tlds=HEURISTIC_TLDS,
            limit=0,
        )
        == []
    )


def test_nome_so_generico_gera_rotulo_completo_sem_nucleo() -> None:
    assert generate_labels(None, "Comércio Ltda") == ["comercio"]


def test_rotulo_com_menos_de_quatro_caracteres_e_descartado() -> None:
    assert generate_labels(None, "Ai Ltda") == []


def test_rotulo_com_mais_de_63_caracteres_e_descartado() -> None:
    assert generate_labels(None, "a" * 64 + " Ltda") == []


def test_fantasia_igual_a_razao_nao_repete_rotulo() -> None:
    assert generate_labels("Exemplo Teste", "Exemplo Teste") == [
        "exemploteste",
        "exemplo-teste",
    ]


def test_tlds_padrao_da_spec() -> None:
    assert HEURISTIC_TLDS == (".com.br", ".com")


def test_empresa_exemplo_com_tlds_de_teste_e_limite_seis() -> None:
    assert generate_candidates(
        None, "Empresa Exemplo Ltda", tlds=(".example", ".test"), limit=6
    ) == [
        "empresaexemplo.example",
        "empresaexemplo.test",
        "exemplo.example",
        "exemplo.test",
        "empresa-exemplo.example",
        "empresa-exemplo.test",
    ]


def test_e_comercial_vira_e() -> None:
    assert normalize_name("Ana & Silva") == ["ana", "e", "silva"]


@settings(deadline=None, max_examples=200)
@given(
    trade=st.one_of(st.none(), st.text(max_size=80)),
    legal=st.text(max_size=80),
)
def test_todo_rotulo_casa_o_padrao_e_nao_tem_cpf(trade: str | None, legal: str) -> None:
    for label in generate_labels(trade, legal):
        assert LABEL_RE.match(label), label
        assert 4 <= len(label) <= 63, label
        assert not ELEVEN_DIGITS_RE.search(label), label


@pytest.mark.parametrize(
    ("trade_name", "expected_useful"),
    [
        ("Fulano joao.silva@gmail.com", "fulano"),
        ("Fulano JOAO.SILVA@GMAIL.COM", "fulano"),
        ("Fone2132221234 Modas", "modas"),
        ("Disk Gas 3222-1234zap", "diskgas"),
        ("Disk Gas +55 21 3222-1234", "diskgas"),
        ("Disk Gas (21) 3222-1234", "diskgas"),
        ("Disk Gas (21)32221234zap", "diskgas"),
    ],
)
def test_contatos_no_nome_nao_viram_candidato(trade_name: str, expected_useful: str) -> None:
    candidates = generate_candidates(
        trade_name, "Razao Qualquer Ltda", tlds=HEURISTIC_TLDS, limit=50
    )
    own = [c for c in candidates if not c.startswith("razaoqualquer")]
    assert own
    assert any(c.startswith(expected_useful) for c in own)
    for candidate in candidates:
        assert not re.search(r"\d{4}", candidate)
        assert "gmail" not in candidate
        assert "zap" not in candidate
        assert "fone" not in candidate


def test_nome_util_preservado_ao_tirar_email() -> None:
    candidates = generate_candidates(
        "Fulano joao.silva@gmail.com", "Razao Qualquer Ltda", tlds=HEURISTIC_TLDS, limit=50
    )
    assert "fulano.com.br" in candidates


_EMAIL_LEAKS = [
    "Padoca JOAOSILVA@HOTMAIL",
    "Padoca joao.silva@gmail.c",
    "Padoca JOAO.SILVA @GMAIL.COM",
    "Padoca joao.silva@ gmail.com",
    "Padoca joao.silva@gmail,com",
    "Padoca joao.silva arroba gmail.com",
    "Padoca joao.silva(at)gmail.com",
    "Padoca joao.silva [at] gmail.com",
    "Padoca joao.silva at gmail.com",
    "Padoca joao.silva%40gmail.com",
    "Padoca joao.silva&#64;gmail.com",
    "Padoca joao.silva@gmail。com",
    "Padoca joao.silva＠gmail.com",
    "Padoca JOAO.SILVA@GMAILCOM",
    "Padoca joao.silva gmail.com",
]

_PHONE_LEAKS = [
    "Padoca fone3222 final1234",
    "Padoca a3222 b1234",
    "Padoca ddd21 fone3222 final1234",
    "Padoca 3222 1234",
    "Padoca 21 3222 1234",
]


@pytest.mark.parametrize("trade_name", _EMAIL_LEAKS + _PHONE_LEAKS)
def test_contato_fora_do_padrao_nao_vira_candidato(trade_name: str) -> None:
    candidates = generate_candidates(
        trade_name, "Razao Qualquer Ltda", tlds=HEURISTIC_TLDS, limit=50
    )
    assert "padoca.com.br" in candidates
    for candidate in candidates:
        assert not re.search(r"\d{4}", candidate)
        assert not re.search(r"\d", candidate.removesuffix(".com.br").removesuffix(".com"))
        for word in ("gmail", "hotmail", "arroba", "joao", "silva", "fone", "final"):
            assert word not in candidate


@pytest.mark.parametrize("trade_name", _EMAIL_LEAKS + _PHONE_LEAKS)
def test_sanitize_name_nao_deixa_contato(trade_name: str) -> None:
    assert sanitize_name(trade_name) == "Padoca"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Padaria 2 Irmãos", "Padaria 2 Irmãos"),
        ("Auto Center 24h", "Auto Center 24h"),
        ("3M do Brasil", "3M do Brasil"),
        ("Loja 7 Mares", "Loja 7 Mares"),
        ("Casa Mail Center", "Casa Mail Center"),
    ],
)
def test_numeros_curtos_e_nomes_legitimos_preservados(raw: str, expected: str) -> None:
    assert sanitize_name(raw) == expected


def test_dominio_gratuito_colado_ao_texto_sai() -> None:
    assert sanitize_name("Padoca Central JOAO.SILVA2GMAIL.COM") == "Padoca"
