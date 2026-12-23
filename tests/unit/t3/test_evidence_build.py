"""Localização, DDD, redação e montagem da evidência (spec 03, R17, R18, §8)."""

import re
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.domain.enums import EvidenceKind, EvidenceSourceType
from app.services.domain_discovery.constants import EXCERPT_MAX_CHARS
from app.services.domain_discovery.evidence import (
    PageFindings,
    build_evidence,
    find_ddd,
    find_locality,
    redact,
)
from app.services.domain_discovery.name_similarity import NameMatch, name_keys, name_score
from app.services.domain_discovery.pages import PageText

NOW = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)
EXATO = "11222333000181"
MESMA_RAIZ = "11222333000262"
OUTRA = "22333444000181"


@pytest.mark.parametrize(
    "texto",
    ["Niterói - RJ", "NITEROI/RJ", "Niterói, RJ", "Niterói, Rio de Janeiro", "Av. X, Niteroi RJ"],
)
def test_locality_achada(texto: str) -> None:
    assert find_locality(texto, "Niterói", "RJ") == "Niterói/RJ"


@pytest.mark.parametrize(
    ("texto", "city", "state"),
    [
        ("Niterói", "Niterói", "RJ"),
        ("Campinas - SP", "Niterói", "RJ"),
        ("Niterói ........................................ rj", "Niterói", "RJ"),
        ("Niterói - RJ", None, "RJ"),
        ("Niterói - RJ", "Niterói", None),
        ("Rio - RJ", "Rio", "RJ"),
    ],
)
def test_locality_ausente(texto: str, city: str | None, state: str | None) -> None:
    assert find_locality(texto, city, state) is None


def test_locality_uf_alem_de_30_caracteres() -> None:
    assert find_locality("Niterói" + " " * 40 + "RJ", "Niterói", "RJ") is None


@pytest.mark.parametrize(
    ("texto", "uf", "esperado"),
    [
        ("(21) 5555-0100", "RJ", "21"),
        ("+55 21 95555-0100", "RJ", "21"),
        ("(11) 5555-0100", "RJ", None),
        ("sem telefone", "RJ", None),
        ("(21) 5555-0100", None, None),
    ],
)
def test_ddd(texto: str, uf: str | None, esperado: str | None) -> None:
    assert find_ddd(texto, uf) == esperado


@given(st.text(max_size=120), st.sampled_from(["RJ", "SP", "MG"]))
def test_ddd_nunca_passa_de_2_digitos(prefixo: str, uf: str) -> None:
    resultado = find_ddd(f"{prefixo} (21) 5555-0100 (11) 95555-0100 (31) 3333-4444", uf)
    assert resultado is None or (len(resultado) == 2 and resultado.isdigit())


def test_redact_email_telefone_cpf() -> None:
    assert redact("a@b.example") == "[email]"
    assert redact("ligue (21) 5555-0100 já") == "ligue [telefone] já"
    assert redact("+55 21 95555-0100") == "[telefone]"
    assert redact("CPF 123.456.789-09") == "CPF [documento]"
    assert redact("CPF 12345678909") == "CPF [documento]"


def test_redact_corta_e_remove_controle() -> None:
    assert len(redact("x" * 500)) == EXCERPT_MAX_CHARS
    assert redact("a\x00b\x1fc") == "abc"


def test_redact_nao_vaza_digitos_de_contato() -> None:
    saida = redact("fale: joao@x.example, (21) 95555-0100, 123.456.789-09")
    assert not any(ch.isdigit() for ch in saida)
    assert "@" not in saida


def _build(*pages: PageFindings) -> list:  # type: ignore[type-arg]
    return build_evidence(pages, company_cnpj=EXATO, domain_id=uuid4(), company_id=uuid4(), now=NOW)


def _page(url: str = "https://a.example/", **kw: object) -> PageFindings:
    base: dict[str, object] = {
        "url": url,
        "cnpjs": (),
        "locality": None,
        "ddd": None,
        "name": None,
    }
    base.update(kw)
    return PageFindings(**base)  # type: ignore[arg-type]


def test_cnpjs_viram_evidencias() -> None:
    ev = _build(_page(cnpjs=(EXATO, MESMA_RAIZ, OUTRA)))
    assert [(e.kind, e.excerpt) for e in ev] == [
        (EvidenceKind.CNPJ_EXACT, "CNPJ 11.222.333/0001-81"),
        (EvidenceKind.CNPJ_SAME_ROOT, "CNPJ 11.222.333/0002-62"),
        (EvidenceKind.CNPJ_OTHER_ROOT, "CNPJ de outra raiz"),
    ]
    assert all("22.333.444" not in e.excerpt for e in ev)


def test_campos_fixos() -> None:
    company_id = uuid4()
    ev = build_evidence(
        [_page(cnpjs=(EXATO,))],
        company_cnpj=EXATO,
        domain_id=uuid4(),
        company_id=company_id,
        now=NOW,
    )
    assert ev[0].captured_at == NOW
    assert ev[0].source_type is EvidenceSourceType.PAGE_TEXT
    assert ev[0].company_id == company_id


def test_name_match_limiar_e_redacao() -> None:
    fraco = NameMatch(score=0.8499, field="title", excerpt="Empresa")
    assert _build(_page(name=fraco)) == []
    forte = NameMatch(
        score=0.85, field="body", excerpt="Empresa x@y.example (21) 5555-0100 contato"
    )
    ev = _build(_page(name=forte))
    assert ev[0].kind is EvidenceKind.NAME_MATCH
    assert ev[0].excerpt == "Empresa [email] [telefone] contato"


def test_locality_ddd_e_url_sem_query() -> None:
    ev = _build(_page("https://a.example/c?q=1#f", locality="Niterói/RJ", ddd="21"))
    assert [(e.kind, e.excerpt) for e in ev] == [
        (EvidenceKind.CITY_STATE, "Niterói/RJ"),
        (EvidenceKind.AREA_CODE, "DDD 21"),
    ]
    assert ev[0].source_url == "https://a.example/c"


def test_url_longa_descartada_sem_erro() -> None:
    url = "https://a.example/" + "a" * (2049 - len("https://a.example/"))
    assert len(url) == 2049
    assert _build(_page(url, cnpjs=(EXATO,))) == []
    ok = "https://a.example/" + "a" * (2048 - len("https://a.example/"))
    assert len(_build(_page(ok, cnpjs=(EXATO,)))) == 1


def test_ordem_por_tipo_e_url_e_repeticao() -> None:
    ev = _build(
        _page("https://a.example/z", cnpjs=(EXATO,), ddd="21"),
        _page("https://a.example/b", cnpjs=(EXATO, OUTRA), locality="Niterói/RJ"),
        _page("https://a.example/b", cnpjs=(OUTRA,)),
    )
    assert [(e.kind.value, e.source_url[-1]) for e in ev] == [
        ("CNPJ_EXACT", "b"),
        ("CNPJ_EXACT", "z"),
        ("CNPJ_OTHER_ROOT", "b"),
        ("CITY_STATE", "b"),
        ("AREA_CODE", "z"),
    ]


def test_url_sem_caracteres_de_controle() -> None:
    ev = _build(_page("https://a.example/a\x1fb\x00", cnpjs=(EXATO,)))
    assert ev[0].source_url == "https://a.example/ab"


_TELEFONES_E_CPFS = [
    "21 9 9999 8888",
    "99999 8888",
    "3333 4444",
    "3333.4444",
    "(21) 3333 - 4444",
    "(21) 3333\u20114444",
    "+351 912 345 678",
    "0800 12 3456",
    "(21) 9 9999-8888",
    "123456789-09",
    "123 456 789 09",
    "123.456.789/09",
    "123.456.789 - 09",
    "１２３４５６７８９０１",
]


@pytest.mark.parametrize("texto", _TELEFONES_E_CPFS)
def test_redact_nao_deixa_passar_telefone_nem_cpf(texto: str) -> None:
    saida = redact(f"fale {texto} agora")
    assert not re.search(r"\d{3}", saida)
    assert saida.startswith("fale ")
    assert saida.endswith(" agora")
    assert "(" not in saida


def test_redact_email_com_acento_inteiro() -> None:
    assert redact("a joão@empresa.com.br b") == "a [email] b"


def test_redact_mantem_cnpj_valido_e_troca_14_digitos_invalidos() -> None:
    assert redact("CNPJ 11.222.333/0001-81 ok") == "CNPJ 11.222.333/0001-81 ok"
    assert redact("CNPJ 11222333000181 ok") == "CNPJ 11222333000181 ok"
    assert redact("n 11222333000182 ok") == "n [telefone] ok"


def test_redact_remove_controle_e_formato() -> None:
    assert redact("a\u202eb\u200bc\x07d\te") == "abcd e"


def test_name_match_com_telefone_na_borda_da_janela_nao_vaza_digitos() -> None:
    keys = name_keys(None, "Empresa Exemplo Ltda")
    for enchimento in range(0, 60):
        body = "Empresa Exemplo " + "a" * enchimento + " tel (21) 99876-5432 fim"
        match = name_score(keys, PageText("", "", (), body), candidate_fqdn="x.example")
        assert match is not None
        assert not re.search(r"\d{3}", redact(match.excerpt)), match.excerpt
        assert not re.search(r"\d{3}", match.excerpt), match.excerpt
    body = "9 8765 4321 " * 3 + "x" * 100 + "Empresa Exemplo"
    match = name_score(keys, PageText("", "", (), body), candidate_fqdn="x.example")
    assert match is not None
    assert not re.search(r"\d{3}", match.excerpt)


def test_url_sem_userinfo_e_sem_controle_unicode() -> None:
    ev = _build(
        _page("https://joao%40gmail.com:x@site.example:8080/p\u202e\u200bq", cnpjs=(EXATO,))
    )
    assert ev[0].source_url == "https://site.example:8080/pq"
