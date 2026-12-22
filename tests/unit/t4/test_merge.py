"""R21, R29, R33: junção dos contatos das páginas de um domínio. Sem rede, sem banco."""

from __future__ import annotations

from datetime import UTC, datetime

from app.domain.enums import ContactType, EvidenceSourceType, PageKind
from app.domain.models import ExtractedContact
from app.services.contact_extraction.extractor import SiteContact
from app.services.crawling.merge import Merged, merge_contacts

CAPTURADO = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
HOME = "https://empresa.example/"
CONTATO = "https://empresa.example/contato"


def _sc(
    valor: str,
    *,
    tipo: ContactType = ContactType.EMAIL,
    fonte: EvidenceSourceType = EvidenceSourceType.PAGE_TEXT,
    url: str = HOME,
    pessoal: bool = False,
    desofuscado: bool = False,
    trecho: str = "contato",
) -> SiteContact:
    contato = ExtractedContact(
        type=tipo,
        normalized_value=valor,
        page_url=url,
        page_kind=PageKind.HOME,
        source_type=fonte,
        context=trecho,
        site_registrable_domain="empresa.example",
        looks_personal=pessoal,
        deobfuscated=desofuscado,
    )
    return SiteContact(contact=contato, captured_at=CAPTURADO, excerpt=trecho)


def test_entrada_vazia_devolve_resultado_vazio() -> None:
    assert merge_contacts([]) == Merged((), 0)
    assert merge_contacts([[], []]) == Merged((), 0)


def test_mesmo_valor_em_duas_paginas_vira_um_contato_da_fonte_mais_forte() -> None:
    pagina_home = [_sc("vendas@empresa.example", fonte=EvidenceSourceType.PAGE_TEXT)]
    pagina_contato = [
        _sc("vendas@empresa.example", fonte=EvidenceSourceType.MAILTO, url=CONTATO),
    ]

    resultado = merge_contacts([pagina_home, pagina_contato])

    assert len(resultado.contacts) == 1
    vencedor = resultado.contacts[0].contact
    assert vencedor.source_type is EvidenceSourceType.MAILTO
    assert vencedor.page_url == CONTATO
    assert resultado.truncated == 0


def test_empate_de_forca_vence_a_primeira_pagina() -> None:
    pagina_home = [_sc("vendas@empresa.example", url=HOME)]
    pagina_contato = [_sc("vendas@empresa.example", url=CONTATO)]

    resultado = merge_contacts([pagina_home, pagina_contato])

    assert len(resultado.contacts) == 1
    assert resultado.contacts[0].contact.page_url == HOME


def test_empate_entre_legivel_e_desofuscado_vence_o_legivel() -> None:
    pagina_home = [_sc("vendas@empresa.example", url=HOME, desofuscado=True)]
    pagina_contato = [_sc("vendas@empresa.example", url=CONTATO, desofuscado=False)]

    resultado = merge_contacts([pagina_home, pagina_contato])

    assert len(resultado.contacts) == 1
    vencedor = resultado.contacts[0].contact
    assert vencedor.page_url == CONTATO
    assert vencedor.deobfuscated is False


def test_empate_legivel_primeiro_tambem_vence_o_legivel() -> None:
    pagina_home = [_sc("vendas@empresa.example", url=HOME, desofuscado=False)]
    pagina_contato = [_sc("vendas@empresa.example", url=CONTATO, desofuscado=True)]

    resultado = merge_contacts([pagina_home, pagina_contato])

    vencedor = resultado.contacts[0].contact
    assert vencedor.page_url == HOME
    assert vencedor.deobfuscated is False


def test_fonte_mais_forte_vence_antes_da_legibilidade() -> None:
    # R21: a força da fonte vem antes da legibilidade (MAILTO desofuscado > PAGE_TEXT legível).
    pagina_home = [_sc("vendas@empresa.example", url=HOME, desofuscado=False)]
    pagina_contato = [
        _sc(
            "vendas@empresa.example",
            url=CONTATO,
            fonte=EvidenceSourceType.MAILTO,
            desofuscado=True,
        ),
    ]

    resultado = merge_contacts([pagina_home, pagina_contato])

    vencedor = resultado.contacts[0].contact
    assert vencedor.source_type is EvidenceSourceType.MAILTO
    assert vencedor.page_url == CONTATO


def test_looks_personal_e_ou_entre_ocorrencias() -> None:
    pagina_home = [_sc("joao@empresa.example", pessoal=True)]
    pagina_contato = [_sc("joao@empresa.example", pessoal=False, url=CONTATO)]

    resultado = merge_contacts([pagina_home, pagina_contato])

    assert resultado.contacts[0].contact.looks_personal is True


def test_looks_personal_falso_quando_nenhuma_ocorrencia_e_marcada() -> None:
    pagina_home = [_sc("vendas@empresa.example", pessoal=False)]
    pagina_contato = [_sc("vendas@empresa.example", pessoal=False, url=CONTATO)]

    resultado = merge_contacts([pagina_home, pagina_contato])

    assert resultado.contacts[0].contact.looks_personal is False


def test_deobfuscated_e_por_e_legivel_numa_pagina_torna_falso() -> None:
    pagina_home = [_sc("vendas@empresa.example", desofuscado=True)]
    pagina_contato = [_sc("vendas@empresa.example", desofuscado=False, url=CONTATO)]

    resultado = merge_contacts([pagina_home, pagina_contato])

    assert resultado.contacts[0].contact.deobfuscated is False


def test_deobfuscated_e_verdadeiro_se_todas_as_ocorrencias_vieram_de_desofuscacao() -> None:
    pagina_home = [_sc("vendas@empresa.example", desofuscado=True)]
    pagina_contato = [_sc("vendas@empresa.example", desofuscado=True, url=CONTATO)]

    resultado = merge_contacts([pagina_home, pagina_contato])

    assert resultado.contacts[0].contact.deobfuscated is True


def test_sessenta_emails_em_duas_paginas_geram_cinquenta_e_truncam_dez() -> None:
    pagina_home = [_sc(f"a{i:02d}@empresa.example", url=HOME) for i in range(30)]
    pagina_contato = [_sc(f"b{i:02d}@empresa.example", url=CONTATO) for i in range(30)]

    resultado = merge_contacts([pagina_home, pagina_contato])

    valores = [c.contact.normalized_value for c in resultado.contacts]
    assert len(valores) == 50
    assert resultado.truncated == 10
    # O excedente cai na ordem de ocorrência: ficam os 30 da home e os 20 primeiros do contato.
    esperados = [f"a{i:02d}@empresa.example" for i in range(30)] + [
        f"b{i:02d}@empresa.example" for i in range(20)
    ]
    assert valores == esperados


def test_teto_de_telefones_e_separado_do_teto_de_emails() -> None:
    emails = [_sc(f"e{i:02d}@empresa.example") for i in range(60)]
    telefones = [
        _sc(f"+55119{i:08d}", tipo=ContactType.PHONE, fonte=EvidenceSourceType.TEL)
        for i in range(60)
    ]

    resultado = merge_contacts([emails + telefones])

    emails_gravados = [c for c in resultado.contacts if c.contact.type is ContactType.EMAIL]
    telefones_gravados = [c for c in resultado.contacts if c.contact.type is ContactType.PHONE]
    assert len(emails_gravados) == 50
    assert len(telefones_gravados) == 50
    assert resultado.truncated == 20


def test_saida_ordenada_por_tipo_com_email_antes_de_telefone() -> None:
    pagina = [
        _sc("+5511999990000", tipo=ContactType.PHONE, fonte=EvidenceSourceType.TEL),
        _sc("vendas@empresa.example"),
    ]

    resultado = merge_contacts([pagina])

    assert [c.contact.type for c in resultado.contacts] == [
        ContactType.EMAIL,
        ContactType.PHONE,
    ]


def test_sem_excedente_truncated_e_zero() -> None:
    pagina_home = [_sc("vendas@empresa.example")]
    pagina_contato = [_sc("suporte@empresa.example", url=CONTATO)]

    resultado = merge_contacts([pagina_home, pagina_contato])

    assert len(resultado.contacts) == 2
    assert resultado.truncated == 0
