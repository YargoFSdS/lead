"""Consulta e filtro de resultados da busca paga (spec 03, R33, R35, R36; plano T3-42)."""

from __future__ import annotations

import re
import uuid

import pytest

from app.domain.models import SearchResult
from app.repositories.models import CompanyRow
from app.services.domain_discovery.blocklist import BlockCategory, Blocklist
from app.services.domain_discovery.search_flow import build_queries, filter_results

CNPJ = "11222333000181"
CNPJ_FORMATTED = "11.222.333/0001-81"
BLOCKLIST = Blocklist({"rede-social.example": BlockCategory.SOCIAL})


def _company(
    *,
    legal: str | None = "Empresa Exemplo Ltda",
    trade: str | None = None,
    city: str | None = "Niterói",
    state: str | None = "RJ",
) -> CompanyRow:
    return CompanyRow(
        id=uuid.uuid4(),
        cnpj=CNPJ,
        cnpj_root=CNPJ[:8],
        is_head=True,
        legal_name=legal,
        trade_name=trade,
        city=city,
        state=state,
    )


def _results(*urls: str) -> list[SearchResult]:
    return [SearchResult(position=i, url=u, title="T", snippet="S") for i, u in enumerate(urls, 1)]


def _filter(
    urls: list[str],
    *,
    shared: set[str] | None = None,
    rejected: set[str] | None = None,
    limit: int = 5,
) -> list[str]:
    return filter_results(
        _results(*urls),
        blocklist=BLOCKLIST,
        is_free_email=lambda d: d == "correio-gratis.example",
        shared=shared or set(),
        rejected=rejected or set(),
        limit=limit,
    )


def test_consulta_com_fantasia_usa_a_fantasia_sem_sufixo() -> None:
    company = _company(trade="Padaria Pão Quente Ltda")
    assert build_queries(company, max_queries=1) == ["Padaria Pão Quente Niterói RJ"]


def test_consulta_sem_fantasia_usa_a_razao_social_sem_sufixo() -> None:
    assert build_queries(_company(), max_queries=1) == ["Empresa Exemplo Niterói RJ"]


def test_consulta_sem_municipio_omite_municipio_e_uf() -> None:
    company = _company(city=None, state=None)
    assert build_queries(company, max_queries=1) == ["Empresa Exemplo"]


def test_consulta_sem_municipio_mantem_a_uf() -> None:
    assert build_queries(_company(city=None), max_queries=1) == ["Empresa Exemplo RJ"]


def test_razao_social_com_cpf_nao_leva_cpf_na_consulta() -> None:
    company = _company(legal="Maria Souza 123.456.789-09 ME", city=None, state=None)
    queries = build_queries(company, max_queries=2)
    assert queries[0] == "Maria Souza"
    assert "123" not in " ".join(queries)
    assert queries[1] == '"Maria Souza" CNPJ 11.222.333/0001-81'


def test_segunda_consulta_traz_razao_social_e_cnpj_formatado() -> None:
    company = _company(trade="Pão Quente")
    assert build_queries(company, max_queries=2) == [
        "Pão Quente Niterói RJ",
        '"Empresa Exemplo" CNPJ 11.222.333/0001-81',
    ]


def test_sufixo_com_pontuacao_e_dois_tokens_sai_do_fim() -> None:
    company = _company(legal="Exemplo Comércio, S.A.", city=None, state=None)
    assert build_queries(company, max_queries=1) == ["Exemplo Comércio"]


def test_sem_nome_nao_ha_consulta() -> None:
    assert build_queries(_company(legal=None, trade=None), max_queries=2) == []


def test_filtro_devolve_so_dominios_registraveis_na_ordem() -> None:
    urls = ["https://www.alfa.example/a?q=1", "http://sub.beta.example/x#f"]
    assert _filter(urls) == ["alfa.example", "beta.example"]


def test_filtro_descarta_blocklist_gratuito_compartilhado_e_rejeitado() -> None:
    urls = [
        "https://rede-social.example/perfil",
        "https://www.rede-social.example/perfil2",
        "https://correio-gratis.example/",
        "https://compartilhado.example/",
        "https://rejeitado.example/",
        "https://bom.example/",
    ]
    result = _filter(urls, shared={"compartilhado.example"}, rejected={"rejeitado.example"})
    assert result == ["bom.example"]


def test_filtro_descarta_repeticoes_e_urls_invalidas() -> None:
    urls = ["https://a.example/1", "https://www.a.example/2", "nao é url", "", "https://[::1"]
    assert _filter(urls) == ["a.example"]


def test_filtro_corta_no_limite() -> None:
    urls = [f"https://site{i}.example/" for i in range(8)]
    assert _filter(urls, limit=5) == [f"site{i}.example" for i in range(5)]


_PHONE_LIKE = re.compile(r"\d(?:[\s.\-/()]*\d){7,}")


@pytest.mark.parametrize(
    ("trade", "expected"),
    [
        ("DISK GAS 21 99999-8888", "DISK GAS"),
        ("DISK GAS +55 21 99999-8888", "DISK GAS"),
        ("JOAO SILVA joao.silva@gmail.com", "JOAO SILVA"),
        ("JOAO SILVA JOAO.SILVA@GMAIL.COM", "JOAO SILVA"),
        ("JOSE (21) 3333-4444 ME", "JOSE"),
        ("(21) 3333-4444 Padaria Central", "Padaria Central"),
        ("Padaria Central 2133334444", "Padaria Central"),
    ],
)
def test_consulta_nao_leva_telefone_nem_email_do_nome(trade: str, expected: str) -> None:
    company = _company(legal=trade, trade=trade, city=None, state=None)
    built = build_queries(company, max_queries=2)
    assert built[0] == expected
    for query in built:
        assert "@" not in query
        assert _PHONE_LIKE.search(query.replace(CNPJ_FORMATTED, "")) is None


def test_nome_so_com_contato_nao_gera_consulta() -> None:
    company = _company(legal="(21) 99999-8888", trade="a@b.com", city=None, state=None)
    assert build_queries(company, max_queries=2) == []
