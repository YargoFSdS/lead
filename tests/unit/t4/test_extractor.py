"""Testes unitários do extrator (spec 04 R21–R24, R28, R29; §8 `test_extractor.py`)."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest

from app.domain.enums import ContactType, EvidenceSourceType, PageKind
from app.services.contact_extraction import ExtractionResult, SiteContact, extract_contacts
from app.services.contact_extraction import extractor as extractor_module

CAPTURED = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
CHAVES = {
    "personal_emails_marked",
    "personal_phones_marked",
    "deobfuscated",
    "obfuscated_skipped",
    "technical_emails_skipped",
    "junk_skipped",
    "contacts_truncated",
    "extract_errors",
    "skipped_oversized",
}


def _run(
    body: str,
    *,
    url: str = "https://empresa.example/contato",
    kind: PageKind = PageKind.CONTACT,
    site: str = "empresa.example",
    head: str = "",
) -> ExtractionResult:
    html = f"<html><head>{head}</head><body>{body}</body></html>"
    return extract_contacts(
        html, page_url=url, page_kind=kind, site_fqdn=site, captured_at=CAPTURED
    )


def _por_valor(result: ExtractionResult, valor: str) -> SiteContact:
    achados = [c for c in result.contacts if c.contact.normalized_value == valor]
    assert len(achados) == 1
    return achados[0]


def _ld(data: object) -> str:
    return f'<script type="application/ld+json">{json.dumps(data)}</script>'


def test_mesmo_valor_em_mailto_texto_e_jsonld_vira_um_contato_mailto() -> None:
    ld = _ld({"@type": "Organization", "email": "vendas@empresa.example"})
    r = _run(
        '<p>Fale: vendas@empresa.example <a href="mailto:vendas@empresa.example">e-mail</a></p>',
        head=ld,
    )

    assert len(r.contacts) == 1
    assert r.contacts[0].contact.source_type is EvidenceSourceType.MAILTO


def test_jsonld_vence_o_texto() -> None:
    ld = _ld({"@type": "Organization", "email": "vendas@empresa.example"})
    r = _run("<p>vendas@empresa.example</p>", head=ld)

    assert _por_valor(r, "vendas@empresa.example").contact.source_type is (
        EvidenceSourceType.STRUCTURED_DATA
    )


def test_ordenacao_email_antes_de_telefone_e_forca_da_fonte() -> None:
    r = _run(
        "<p>Ligue (11) 3333-4444 ou escreva a texto@empresa.example</p>"
        '<p><a href="tel:+551133335555">tel</a> <a href="mailto:link@empresa.example">m</a></p>'
        '<p><a href="mailto:primeiro@empresa.example">m</a></p>'
    )

    linhas = [(c.contact.type, c.contact.source_type) for c in r.contacts]
    assert linhas == [
        (ContactType.EMAIL, EvidenceSourceType.MAILTO),
        (ContactType.EMAIL, EvidenceSourceType.MAILTO),
        (ContactType.EMAIL, EvidenceSourceType.PAGE_TEXT),
        (ContactType.PHONE, EvidenceSourceType.TEL),
        (ContactType.PHONE, EvidenceSourceType.PAGE_TEXT),
    ]
    emails = [c.contact.normalized_value for c in r.contacts if c.contact.type is ContactType.EMAIL]
    assert emails[:2] == ["link@empresa.example", "primeiro@empresa.example"]


def test_ordem_do_documento_dentro_da_mesma_fonte() -> None:
    r = _run("<p>b@empresa.example</p><p>a@empresa.example</p>")

    assert [c.contact.normalized_value for c in r.contacts] == [
        "b@empresa.example",
        "a@empresa.example",
    ]


def test_sessenta_emails_viram_cinquenta() -> None:
    corpo = "".join(f"<li>pessoa{i:02d}@empresa.example</li>" for i in range(60))
    r = _run(f"<ul>{corpo}</ul>")

    assert len(r.contacts) == 50
    assert r.counters["contacts_truncated"] == 10
    assert r.contacts[0].contact.normalized_value == "pessoa00@empresa.example"


def test_sessenta_telefones_viram_cinquenta() -> None:
    corpo = "".join(f"<li>(11) 3{i:03d}-{4000 + i}</li>" for i in range(60))
    r = _run(f"<ul>{corpo}</ul>")

    telefones = [c for c in r.contacts if c.contact.type is ContactType.PHONE]
    assert len(telefones) == 50
    assert r.counters["contacts_truncated"] == 10


def test_todos_os_contadores_existem_e_comecam_em_zero() -> None:
    r = _run("<p>nada aqui</p>")

    assert set(r.counters) == CHAVES
    assert all(v == 0 for v in r.counters.values())
    assert r.contacts == ()


def test_contadores_de_lixo_e_tecnicos() -> None:
    r = _run(
        "<p>logo@2x.png noreply@empresa.example vendas@exemplo.com vendas@empresa.example</p>"
        '<a href="mailto:noreply@empresa.example">x</a>'
    )

    assert r.counters["junk_skipped"] == 2
    assert r.counters["technical_emails_skipped"] == 1
    assert [c.contact.normalized_value for c in r.contacts] == ["vendas@empresa.example"]


def test_personal_emails_marked_conta_por_email_distinto() -> None:
    r = _run(
        '<p>joao.silva@empresa.example <a href="mailto:joao.silva@empresa.example">j</a></p>'
        "<p>contato@empresa.example</p>"
    )

    assert _por_valor(r, "joao.silva@empresa.example").contact.looks_personal is True
    assert _por_valor(r, "contato@empresa.example").contact.looks_personal is False
    assert r.counters["personal_emails_marked"] == 1


def test_telefone_fora_de_no_person_nao_e_pessoal() -> None:
    r = _run('<p>(11) 3333-4444</p><a href="tel:+551133335555">t</a>')

    assert len(r.contacts) == 2
    assert all(c.contact.looks_personal is False for c in r.contacts)
    assert all(c.contact.deobfuscated is False for c in r.contacts)
    assert r.counters["personal_phones_marked"] == 0


def test_jsonld_person_marca_email_e_telefone() -> None:
    ld = _ld(
        {
            "@type": "Person",
            "email": "contato@empresa.example",
            "telephone": "+55 11 3333-4444",
        }
    )
    r = _run("<p>oi</p>", head=ld)

    assert all(c.contact.looks_personal for c in r.contacts)
    assert len(r.contacts) == 2
    assert r.counters["personal_emails_marked"] == 1
    assert r.counters["personal_phones_marked"] == 1


def test_valor_em_organization_e_person_vira_um_contato_pessoal() -> None:
    ld = _ld(
        {
            "@graph": [
                {"@type": "Organization", "email": "contato@empresa.example"},
                {"@type": "Person", "email": "contato@empresa.example"},
            ]
        }
    )
    r = _run("<p>oi</p>", head=ld)

    assert len(r.contacts) == 1
    assert r.contacts[0].contact.looks_personal is True


def test_jsonld_lido_antes_de_prune_hidden() -> None:
    ld = _ld({"@type": "Organization", "email": "vendas@empresa.example"})
    r = extract_contacts(
        f"<html><body><div hidden>{ld}</div></body></html>",
        page_url="https://empresa.example/",
        page_kind=PageKind.HOME,
        site_fqdn="empresa.example",
        captured_at=CAPTURED,
    )

    assert len(r.contacts) == 1


def test_structured_data_sem_contexto_e_com_hint() -> None:
    ld = _ld({"@type": "Organization", "contactType": "sales", "email": "vendas@empresa.example"})
    r = _run("<p>oi</p>", head=ld)
    contato = r.contacts[0]

    assert contato.contact.context == ""
    assert contato.contact.structured_hint == "sales"
    assert contato.excerpt == "JSON-LD Organization (sales): vendas@empresa.example"


def test_page_url_sem_query_e_fragmento_e_campos_fixos() -> None:
    r = _run(
        "<p>vendas@empresa.example</p>",
        url="https://www.empresa.example/contato?utm=1&x=2#topo",
        kind=PageKind.CONTACT,
        site="www.empresa.example",
    )
    c = r.contacts[0]

    assert c.contact.page_url == "https://www.empresa.example/contato"
    assert c.contact.page_kind is PageKind.CONTACT
    assert c.contact.site_registrable_domain == "empresa.example"
    assert c.captured_at == CAPTURED
    assert 1 <= len(c.excerpt) <= 160
    assert "Fale" not in c.contact.context


def test_contexto_vem_do_bloco() -> None:
    r = _run("<p>Comercial: vendas@empresa.example</p>")

    assert r.contacts[0].contact.context == "Comercial:"
    assert r.contacts[0].excerpt == "Comercial: vendas@empresa.example"


def test_texto_oculto_e_comentario_nao_sao_fonte() -> None:
    r = _run(
        '<p style="display:none">oculto@empresa.example</p><!-- coment@empresa.example -->'
        '<a style="visibility:hidden" href="mailto:isca@empresa.example">x</a>'
        '<script>var a = "script@empresa.example";</script>'
    )

    assert r.contacts == ()


def test_excecao_no_parser_vira_resultado_vazio(monkeypatch: pytest.MonkeyPatch) -> None:
    def explode(html: str) -> object:
        raise RuntimeError("boom")

    monkeypatch.setattr(extractor_module, "parse", explode)
    r = _run("<p>vendas@empresa.example</p>")

    assert r.contacts == ()
    assert set(r.counters) == CHAVES
    assert r.counters["extract_errors"] == 1
    assert all(v == 0 for k, v in r.counters.items() if k != "extract_errors")


def test_pagina_sem_erro_tem_extract_errors_zero() -> None:
    assert _run("<p>vendas@empresa.example</p>").counters["extract_errors"] == 0


def test_html_vazio_e_lixo() -> None:
    for html in ("", "<<<>>>", "\x00\x01"):
        r = extract_contacts(
            html,
            page_url="https://empresa.example/",
            page_kind=PageKind.HOME,
            site_fqdn="empresa.example",
            captured_at=CAPTURED,
        )
        assert r.contacts == ()


def test_mailto_varios_destinatarios_e_parametros_ignorados() -> None:
    r = _run('<a href="mailto:A@empresa.example,b@empresa.example?cc=c@empresa.example">x</a>')

    assert [c.contact.normalized_value for c in r.contacts] == [
        "a@empresa.example",
        "b@empresa.example",
    ]


def test_links_de_mensageiros_nao_sao_fonte() -> None:
    r = _run(
        '<a href="https://wa.me/5511988880101">w</a><a href="sms:+5511988880101">s</a>'
        '<a href="callto:+5511988880101">c</a>'
    )

    assert r.contacts == ()


def test_resultado_sem_campo_acima_de_320() -> None:
    r = _run("<p>" + "x " * 400 + "vendas@empresa.example</p>")

    for c in r.contacts:
        assert len(c.excerpt) <= 160
        assert len(c.contact.context) <= 320
        assert len(c.contact.page_url) <= 300


# --- T4-32: desofuscação (R25), combinação de marcas (R21) e trecho (R27) ---------------------

CF_VENDAS = "2056454e44415360454d50524553410e4558414d504c45"
CF_COMPRAS = "20434f4d5052415360454d50524553410e4558414d504c45"


def test_d1_vira_page_text_desofuscado_com_trecho_publicado() -> None:
    r = _run("<p>Comercial: vendas [at] empresa [dot] example</p>")
    c = r.contacts[0]

    assert c.contact.normalized_value == "vendas@empresa.example"
    assert c.contact.source_type is EvidenceSourceType.PAGE_TEXT
    assert c.contact.deobfuscated is True
    assert "vendas [at] empresa [dot] example" in c.excerpt
    assert c.contact.context == "Comercial:"
    assert r.counters["deobfuscated"] == 1


def test_desofuscado_com_cara_de_pessoa_sai_com_as_duas_marcas() -> None:
    r = _run("<p>joao.silva [at] empresa [dot] example</p>")
    c = r.contacts[0].contact

    assert c.looks_personal is True
    assert c.deobfuscated is True
    assert r.counters["personal_emails_marked"] == 1
    assert r.counters["deobfuscated"] == 1


def test_ofuscado_e_legivel_nao_leva_marca() -> None:
    r = _run("<p>vendas [at] empresa [dot] example ou vendas@empresa.example</p>")

    assert len(r.contacts) == 1
    assert r.contacts[0].contact.deobfuscated is False
    assert r.counters["deobfuscated"] == 0


def test_d6_e_d5_do_mesmo_valor_sao_um_contato_mailto_desofuscado() -> None:
    r = _run(
        f'<a href="/cdn-cgi/l/email-protection#{CF_VENDAS}">'
        f'<span data-cfemail="{CF_VENDAS}">[email&#160;protected]</span></a>'
    )

    assert len(r.contacts) == 1
    c = r.contacts[0].contact
    assert c.source_type is EvidenceSourceType.MAILTO
    assert c.deobfuscated is True
    assert r.counters["deobfuscated"] == 1
    assert r.counters["obfuscated_skipped"] == 0


def test_d5_mostra_o_valor_decodificado_no_trecho() -> None:
    r = _run(f'<p>Fale: <span data-cfemail="{CF_VENDAS}">[email&#160;protected]</span></p>')
    c = r.contacts[0]

    assert c.contact.source_type is EvidenceSourceType.PAGE_TEXT
    assert c.excerpt == "Fale: vendas@empresa.example"
    assert "protected" not in c.contact.context


def test_d6_com_texto_da_ancora() -> None:
    r = _run(f'<p><a href="/cdn-cgi/l/email-protection#{CF_COMPRAS}">Compras</a></p>')
    c = r.contacts[0]

    assert c.contact.normalized_value == "compras@empresa.example"
    assert c.contact.source_type is EvidenceSourceType.MAILTO
    assert c.excerpt == "Compras → compras@empresa.example"


@pytest.mark.parametrize(
    "marcacao",
    [
        '<span data-cfemail="zz">x</span>',
        '<span data-cfemail="20">x</span>',
        '<span data-cfemail="204f49">x</span>',
        '<a href="/cdn-cgi/l/email-protection">Fale</a>',
        '<a href="/cdn-cgi/l/email-protection#">Fale</a>',
    ],
)
def test_cloudflare_que_nao_decodifica_conta_um_skipped(marcacao: str) -> None:
    r = _run(f"<p>{marcacao}</p>")

    assert r.contacts == ()
    assert r.counters["obfuscated_skipped"] == 1
    assert r.counters["deobfuscated"] == 0


def test_d6_sem_fragmento_com_d5_descendente_nao_conta_nada_alem_do_d5() -> None:
    r = _run(f'<a href="/cdn-cgi/l/email-protection"><span data-cfemail="{CF_VENDAS}">x</span></a>')

    assert len(r.contacts) == 1
    assert r.counters["obfuscated_skipped"] == 0


def test_cloudflare_decodificado_descartado_pelo_filtro_conta_no_contador_de_r22() -> None:
    # "noreply@empresa.example" cifrado com a chave 0x20.
    hex_text = "20" + "".join(f"{ord(ch) ^ 0x20:02x}" for ch in "noreply@empresa.example")
    r = _run(f'<span data-cfemail="{hex_text}">x</span>')

    assert r.contacts == ()
    assert r.counters["technical_emails_skipped"] == 1
    assert r.counters["obfuscated_skipped"] == 0


def test_tecnico_ofuscado_conta_technical() -> None:
    r = _run("<p>noreply [at] empresa [dot] example</p>")

    assert r.contacts == ()
    assert r.counters["technical_emails_skipped"] == 1


def test_lixo_ofuscado_conta_junk() -> None:
    r = _run("<p>nome [at] dominio [dot] com</p>")

    assert r.contacts == ()
    assert r.counters["junk_skipped"] == 1


@pytest.mark.parametrize(
    "trecho",
    ["vendas&#64;empresa.example", "vendas&#x40;empresa&#46;example", "vend&#97;s@empresa.example"],
)
def test_d7_entidades_marcam_deobfuscated(trecho: str) -> None:
    r = _run(f"<p>Contato: {trecho}</p>")

    assert len(r.contacts) == 1
    assert r.contacts[0].contact.deobfuscated is True
    assert r.counters["deobfuscated"] == 1


def test_d7_vale_por_valor_na_pagina() -> None:
    r = _run("<p>vendas&#64;empresa.example e vendas@empresa.example</p>")

    assert r.contacts[0].contact.deobfuscated is True


def test_d4_invisivel_sem_zw_no_trecho() -> None:
    r = _run("<p>Fale: vendas\u200b@empresa.example</p>")

    assert r.contacts[0].contact.deobfuscated is True
    assert "\u200b" not in r.contacts[0].excerpt


def test_n1_e_n2_sao_so_contados() -> None:
    r = _run(
        '<p><span style="unicode-bidi:bidi-override;direction:rtl">elpmaxe.aserpme@cas</span></p>'
        "<p><a href=\"javascript:location='mai'+'lto:x'+'@'+'y.example'\">F</a></p>"
        "<button onclick=\"go('a@b.example')\">b</button>"
    )

    assert r.contacts == ()
    assert r.counters["obfuscated_skipped"] == 3


def test_ofuscado_em_elemento_oculto_e_ignorado() -> None:
    r = _run(
        f'<p style="display:none">isca [at] empresa [dot] example '
        f'<span data-cfemail="{CF_VENDAS}">x</span></p>'
        '<div hidden><a href="/cdn-cgi/l/email-protection">x</a></div>'
    )

    assert r.contacts == ()
    assert r.counters["obfuscated_skipped"] == 0
    assert r.counters["deobfuscated"] == 0


def test_telefone_nunca_e_desofuscado() -> None:
    r = _run("<p>(11) 3333-4444</p>")

    assert r.contacts[0].contact.deobfuscated is False


def test_ordem_legivel_vence_desofuscado_em_empate_de_forca() -> None:
    r = _run("<p>vendas [at] empresa [dot] example</p><p>Fale: vendas@empresa.example</p>")

    assert r.contacts[0].excerpt == "Fale: vendas@empresa.example"


def test_surrogate_solto_no_jsonld_nao_derruba_a_extracao() -> None:
    bloco = (
        '<script type="application/ld+json">{"@type":"Org\\ud800","email":"vendas@empresa.example",'
    )
    bloco += '"contactType":"Ven\\udfffdas"}</script>'
    r = _run("", head=bloco)

    assert [c.contact.normalized_value for c in r.contacts] == ["vendas@empresa.example"]
    for c in r.contacts:
        for campo in (c.excerpt, c.contact.context, c.contact.structured_hint or ""):
            campo.encode("utf-8")
