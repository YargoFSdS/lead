"""JSON-LD: leitura de e-mail e telefone em dados estruturados (spec 04 R21, R24, R29)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.services.contact_extraction.jsonld import JsonLdItem, read_jsonld
from tests.fixtures.t4.build_fixtures import build

LIMITE_BYTES = 262_144
LIMITE_BLOCOS = 20
LIMITE_PROFUNDIDADE = 20
MARCA_ABERTURA = '<script type="application/ld+json">'
MARCA_FECHAMENTO = "</script>"


def _bloco(objeto: object) -> str:
    return json.dumps(objeto, ensure_ascii=False)


def _preenchido(total: int) -> str:
    cabeca = '{"@type":"Organization","email":"contato@empresa.example","pad":"'
    cauda = '"}'
    return cabeca + "x" * (total - len(cabeca) - len(cauda)) + cauda


def _aninhado(niveis: int) -> str:
    interno = '{"email":"contato@empresa.example"}'
    return '{"a":' * (niveis - 1) + interno + "}" * (niveis - 1)


def _bloco_do_html(html: str) -> str:
    inicio = html.index(MARCA_ABERTURA) + len(MARCA_ABERTURA)
    fim = html.index(MARCA_FECHAMENTO, inicio)
    return html[inicio:fim]


@pytest.fixture
def fixtures_jsonld(tmp_path: Path) -> dict[str, str]:
    build(tmp_path)
    pasta = tmp_path / "malicioso"
    return {
        nome: _bloco_do_html((pasta / nome).read_text(encoding="utf-8"))
        for nome in ("jsonld_profundo.html", "jsonld_gigante.html")
    }


def _valores(itens: list[JsonLdItem]) -> list[tuple[str, str]]:
    return [(item.key, item.raw) for item in itens]


def test_organization_email_and_telephone_read() -> None:
    bloco = _bloco(
        {
            "@context": "https://schema.org",
            "@type": "Organization",
            "email": "contato@empresa.example",
            "telephone": "+55 21 3555-0100",
        }
    )
    itens = read_jsonld([bloco])
    assert _valores(itens) == [
        ("email", "contato@empresa.example"),
        ("telephone", "+55 21 3555-0100"),
    ]
    assert all(item.node_type == "Organization" for item in itens)
    assert all(item.hint == "Organization" for item in itens)
    assert not any(item.in_person for item in itens)


def test_local_business_read() -> None:
    bloco = _bloco({"@type": "LocalBusiness", "email": "loja@empresa.example"})
    itens = read_jsonld([bloco])
    assert _valores(itens) == [("email", "loja@empresa.example")]
    assert itens[0].node_type == "LocalBusiness"


def test_contact_type_is_hint_over_type() -> None:
    bloco = _bloco(
        {
            "@type": "ContactPoint",
            "contactType": "customer service",
            "email": "sac@empresa.example",
            "telephone": "+55 21 3555-0199",
        }
    )
    itens = read_jsonld([bloco])
    assert [item.hint for item in itens] == ["customer service", "customer service"]
    assert all(item.node_type == "ContactPoint" for item in itens)


def test_contact_point_in_list_read_in_document_order() -> None:
    bloco = _bloco(
        {
            "@type": "Organization",
            "contactPoint": [
                {"@type": "ContactPoint", "contactType": "sales", "email": "a@empresa.example"},
                {"@type": "ContactPoint", "contactType": "support", "email": "b@empresa.example"},
            ],
        }
    )
    itens = read_jsonld([bloco])
    assert _valores(itens) == [("email", "a@empresa.example"), ("email", "b@empresa.example")]
    assert [item.hint for item in itens] == ["sales", "support"]


def test_graph_nodes_read() -> None:
    bloco = _bloco(
        {
            "@context": "https://schema.org",
            "@graph": [
                {"@type": "WebSite", "name": "Empresa"},
                {"@type": "Organization", "email": "contato@empresa.example"},
            ],
        }
    )
    itens = read_jsonld([bloco])
    assert _valores(itens) == [("email", "contato@empresa.example")]


def test_value_list_reads_each_text() -> None:
    bloco = _bloco(
        {
            "@type": "Organization",
            "email": ["a@empresa.example", "b@empresa.example"],
            "telephone": ["+55 21 3555-0100", "+55 21 3555-0101"],
        }
    )
    itens = read_jsonld([bloco])
    assert _valores(itens) == [
        ("email", "a@empresa.example"),
        ("email", "b@empresa.example"),
        ("telephone", "+55 21 3555-0100"),
        ("telephone", "+55 21 3555-0101"),
    ]


def test_mailto_and_tel_prefix_removed() -> None:
    bloco = _bloco(
        {
            "@type": "Organization",
            "email": "mailto:contato@empresa.example",
            "telephone": "tel:+552135550100",
        }
    )
    itens = read_jsonld([bloco])
    assert _valores(itens) == [
        ("email", "contato@empresa.example"),
        ("telephone", "+552135550100"),
    ]


def test_person_node_marks_email_and_telephone_in_person() -> None:
    bloco = _bloco(
        {
            "@type": "Person",
            "email": "fundador@empresa.example",
            "telephone": "+55 11 98888-0155",
        }
    )
    itens = read_jsonld([bloco])
    assert len(itens) == 2
    assert all(item.in_person for item in itens)
    assert all(item.node_type == "Person" for item in itens)


def test_type_list_containing_person_marks_in_person() -> None:
    bloco = _bloco({"@type": ["Thing", "Person"], "email": "fundador@empresa.example"})
    itens = read_jsonld([bloco])
    assert len(itens) == 1
    assert itens[0].in_person is True


def test_descendant_of_person_inherits_in_person() -> None:
    bloco = _bloco(
        {
            "@type": "Person",
            "worksFor": {
                "@type": "Organization",
                "contactPoint": [{"@type": "ContactPoint", "telephone": "+55 11 3000-0000"}],
            },
        }
    )
    itens = read_jsonld([bloco])
    assert _valores(itens) == [("telephone", "+55 11 3000-0000")]
    assert itens[0].in_person is True
    assert itens[0].node_type == "ContactPoint"


def test_same_value_on_organization_and_person_yields_both_flags() -> None:
    bloco = _bloco(
        {
            "@type": "Organization",
            "email": "contato@empresa.example",
            "founder": {"@type": "Person", "email": "contato@empresa.example"},
        }
    )
    itens = read_jsonld([bloco])
    assert [item.in_person for item in itens] == [False, True]
    assert {item.raw for item in itens} == {"contato@empresa.example"}


def test_hint_falls_back_to_type_when_no_contact_type() -> None:
    bloco = _bloco({"@type": "LocalBusiness", "email": "loja@empresa.example"})
    assert read_jsonld([bloco])[0].hint == "LocalBusiness"


def test_hint_none_without_type_and_contact_type() -> None:
    bloco = _bloco({"email": "contato@empresa.example"})
    item = read_jsonld([bloco])[0]
    assert item.hint is None
    assert item.node_type is None
    assert item.in_person is False


def test_non_text_values_ignored() -> None:
    bloco = _bloco(
        {
            "@type": "Organization",
            "email": 12345,
            "telephone": {"numero": "+55 21 3555-0100"},
            "contato": "contato@empresa.example",
        }
    )
    assert read_jsonld([bloco]) == []


def test_block_over_byte_limit_ignored() -> None:
    assert read_jsonld([_preenchido(LIMITE_BYTES + 1)]) == []


def test_block_at_byte_limit_read() -> None:
    itens = read_jsonld([_preenchido(LIMITE_BYTES)])
    assert _valores(itens) == [("email", "contato@empresa.example")]


def test_over_limit_block_skipped_and_others_read() -> None:
    itens = read_jsonld(
        [
            _preenchido(LIMITE_BYTES + 1),
            _bloco({"@type": "Organization", "email": "contato@empresa.example"}),
        ]
    )
    assert _valores(itens) == [("email", "contato@empresa.example")]


def test_twenty_one_blocks_reads_only_first_twenty() -> None:
    blocos = [
        _bloco({"@type": "Organization", "email": f"n{i:02d}@empresa.example"})
        for i in range(LIMITE_BLOCOS + 1)
    ]
    itens = read_jsonld(blocos)
    assert len(itens) == LIMITE_BLOCOS
    assert itens[-1].raw == f"n{LIMITE_BLOCOS - 1:02d}@empresa.example"


def test_depth_at_limit_read() -> None:
    itens = read_jsonld([_aninhado(LIMITE_PROFUNDIDADE)])
    assert _valores(itens) == [("email", "contato@empresa.example")]


def test_depth_over_limit_block_ignored() -> None:
    assert read_jsonld([_aninhado(LIMITE_PROFUNDIDADE + 1)]) == []


def test_five_thousand_levels_ignored_without_recursion_error(
    fixtures_jsonld: dict[str, str],
) -> None:
    assert read_jsonld([fixtures_jsonld["jsonld_profundo.html"]]) == []


def test_gigante_fixture_over_byte_limit_ignored(fixtures_jsonld: dict[str, str]) -> None:
    bloco = fixtures_jsonld["jsonld_gigante.html"]
    assert len(bloco.encode("utf-8")) > LIMITE_BYTES
    assert read_jsonld([bloco]) == []


def test_invalid_json_ignored() -> None:
    assert read_jsonld(['{"@type":"Organization","email":"contato@empresa.example"']) == []


def test_invalid_block_does_not_stop_next_block() -> None:
    itens = read_jsonld(
        [
            '{"@type": "Organization",, "email": "x@empresa.example"}',
            _bloco({"@type": "Organization", "email": "contato@empresa.example"}),
        ]
    )
    assert _valores(itens) == [("email", "contato@empresa.example")]


def test_no_blocks_returns_empty() -> None:
    assert read_jsonld([]) == []


def test_type_e_contact_type_gigantes_sao_truncados() -> None:
    bloco = _bloco(
        {"@type": "T" * 100_000, "contactType": "C" * 100_000, "email": "a@empresa.example"}
    )

    itens = read_jsonld([bloco])

    assert itens
    assert all(len(i.hint or "") <= 80 and len(i.node_type or "") <= 80 for i in itens)


@pytest.mark.parametrize(
    "tipo",
    ["https://schema.org/Person", "http://schema.org/Person", "schema:Person", "person", "PERSON"],
)
def test_person_por_iri_ou_prefixo_ou_caixa(tipo: str) -> None:
    itens = read_jsonld([_bloco({"@type": tipo, "email": "fundador@empresa.example"})])

    assert len(itens) == 1
    assert itens[0].in_person is True


@pytest.mark.parametrize("tipo", ["https://schema.org/PersonalAssistant", "Persona", "x/Person/y"])
def test_tipo_parecido_com_person_nao_marca(tipo: str) -> None:
    itens = read_jsonld([_bloco({"@type": tipo, "email": "fundador@empresa.example"})])

    assert itens[0].in_person is False


def test_rotulos_sem_surrogate_solto() -> None:
    bloco = '{"@type":["Org\\ud800","X"],"contactType":"V\\udfffendas","email":"a@empresa.example"}'
    (item,) = read_jsonld([bloco])

    for campo in (item.hint, item.node_type):
        assert campo is not None
        campo.encode("utf-8")
