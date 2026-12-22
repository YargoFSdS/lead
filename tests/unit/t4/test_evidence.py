"""Testes unitários de evidência e rótulo (spec 04 R27, §8 `test_evidence.py`)."""

from __future__ import annotations

from app.domain.enums import ContactType, EvidenceSourceType
from app.services.contact_extraction.evidence import REDACTED, make_excerpt, make_label
from app.services.contact_extraction.occurrences import Occurrence

PARAGRAFO = (
    "Responsável: joao.silva@empresa.example, CPF 123.456.789-00, "
    "celular (11) 98888-0101 — comercial: vendas@empresa.example"
)


def _email(block: str, value: str = "vendas@empresa.example", **kw: object) -> Occurrence:
    base: dict[str, object] = {
        "type": ContactType.EMAIL,
        "value": value,
        "source": EvidenceSourceType.PAGE_TEXT,
        "order": 0,
        "block_text": block,
        "published": value,
    }
    base.update(kw)
    return Occurrence(**base)  # type: ignore[arg-type]


def test_janela_de_60_antes_e_60_depois_com_cortes() -> None:
    bloco = "a" * 100 + " vendas@empresa.example " + "b" * 100
    trecho = make_excerpt(_email(bloco))

    assert trecho.startswith("…")
    assert trecho.endswith("…")
    assert "vendas@empresa.example" in trecho
    inicio = bloco.index("vendas")
    assert trecho == "…" + bloco[inicio - 60 : inicio + 22 + 60] + "…"
    assert len(trecho) <= 160


def test_bloco_curto_nao_tem_reticencias() -> None:
    assert make_excerpt(_email("Fale: vendas@empresa.example")) == "Fale: vendas@empresa.example"


def test_privacidade_do_cenario_r27() -> None:
    trecho = make_excerpt(_email(PARAGRAFO))

    assert "vendas@empresa.example" in trecho
    assert "joao.silva" not in trecho
    assert "123.456.789-00" not in trecho
    assert "98888" not in trecho
    assert REDACTED in trecho


def test_redacao_acontece_antes_do_recorte() -> None:
    # o outro e-mail ficaria cortado na borda da janela; deve virar [...] inteiro
    bloco = "x" * 20 + " outra.pessoa@empresa.example " + "y" * 25 + " vendas@empresa.example"
    trecho = make_excerpt(_email(bloco))

    assert "outra" not in trecho
    assert "pessoa" not in trecho
    assert REDACTED in trecho


def test_sequencia_de_sete_digitos_e_redigida() -> None:
    trecho = make_excerpt(_email("Pedido 1234567 vendas@empresa.example"))

    assert "1234567" not in trecho
    assert REDACTED in trecho


def test_seis_digitos_nao_sao_redigidos() -> None:
    assert "123456" in make_excerpt(_email("Ramal 123456 vendas@empresa.example"))


def test_telefone_proprio_nao_e_redigido_e_email_vizinho_sim() -> None:
    occ = Occurrence(
        type=ContactType.PHONE,
        value="+5511988880101",
        source=EvidenceSourceType.PAGE_TEXT,
        order=0,
        block_text="Ligue (11) 98888-0101 ou escreva a vendas@empresa.example",
        published="(11) 98888-0101",
    )
    trecho = make_excerpt(occ)

    assert "(11) 98888-0101" in trecho
    assert "vendas@" not in trecho
    assert REDACTED in trecho


def test_valor_longo_respeita_160() -> None:
    local = "a" * 64
    valor = f"{local}@{'b' * 30}.{'c' * 30}.example"
    trecho = make_excerpt(_email("z" * 90 + f" {valor} " + "w" * 90, value=valor))

    assert 1 <= len(trecho) <= 160


def test_trecho_nunca_vazio() -> None:
    assert make_excerpt(_email("", value="a@b.example", published="")) == "a@b.example"


def test_controle_e_invisiveis_removidos() -> None:
    bloco = "Fale\x00 com\x1f a\u200b gente: vendas@empresa.example\u200d"
    trecho = make_excerpt(_email(bloco))

    for ruim in ("\x00", "\x1f", "\u200b", "\u200d"):
        assert ruim not in trecho


def test_mailto_com_valor_fora_do_texto_usa_ancora_seta_valor() -> None:
    occ = Occurrence(
        type=ContactType.EMAIL,
        value="vendas@empresa.example",
        source=EvidenceSourceType.MAILTO,
        order=0,
        block_text="Fale conosco",
        anchor_text="Fale conosco",
    )

    assert make_excerpt(occ) == "Fale conosco → vendas@empresa.example"


def test_mailto_com_valor_no_texto_usa_janela() -> None:
    occ = Occurrence(
        type=ContactType.EMAIL,
        value="vendas@empresa.example",
        source=EvidenceSourceType.MAILTO,
        order=0,
        block_text="Vendas: vendas@empresa.example",
        published="vendas@empresa.example",
        anchor_text="vendas@empresa.example",
    )

    assert make_excerpt(occ) == "Vendas: vendas@empresa.example"


def test_tel_com_valor_fora_do_texto() -> None:
    occ = Occurrence(
        type=ContactType.PHONE,
        value="+552135550100",
        source=EvidenceSourceType.TEL,
        order=0,
        block_text="Ligue agora",
        anchor_text="Ligue agora",
    )

    assert make_excerpt(occ) == "Ligue agora → +552135550100"


def test_structured_data_formato() -> None:
    def occ(**kw: str | None) -> Occurrence:
        return Occurrence(
            type=ContactType.EMAIL,
            value="vendas@empresa.example",
            source=EvidenceSourceType.STRUCTURED_DATA,
            order=0,
            **kw,  # type: ignore[arg-type]
        )

    assert (
        make_excerpt(occ(structured_type="Organization", structured_hint="sales"))
        == "JSON-LD Organization (sales): vendas@empresa.example"
    )
    assert (
        make_excerpt(occ(structured_type="Organization"))
        == "JSON-LD Organization: vendas@empresa.example"
    )
    assert make_excerpt(occ(structured_hint="sales")) == "JSON-LD (sales): vendas@empresa.example"
    assert make_excerpt(occ()) == "JSON-LD: vendas@empresa.example"


def test_sem_marcador_html() -> None:
    assert "<" not in make_excerpt(_email("Fale: vendas@empresa.example"))


def test_d1_mostra_o_texto_publicado() -> None:
    publicado = "vendas [at] empresa [dot] example"
    occ = _email(f"Comercial: {publicado}", published=publicado, deobfuscated=True)

    assert publicado in make_excerpt(occ)


def test_d1_outro_endereco_publicado_e_redigido() -> None:
    a = "vendas [at] empresa [dot] example"
    b = "diretor [at] empresa [dot] example"
    trecho = make_excerpt(_email(f"{a} e {b}", published=a, deobfuscated=True))

    assert a in trecho
    assert "diretor" not in trecho
    assert REDACTED in trecho


def test_d4_sem_invisiveis() -> None:
    publicado = "ven\u200bdas@empresa.example"
    occ = _email(f"Fale: {publicado}", published=publicado, deobfuscated=True)
    trecho = make_excerpt(occ)

    assert "\u200b" not in trecho
    assert "vendas@empresa.example" in trecho


def test_d5_mostra_valor_decodificado() -> None:
    occ = Occurrence(
        type=ContactType.EMAIL,
        value="vendas@empresa.example",
        source=EvidenceSourceType.MAILTO,
        order=0,
        deobfuscated=True,
        block_text="Contato: [email protected]",
        anchor_text="[email protected]",
    )
    trecho = make_excerpt(occ)

    assert "vendas@empresa.example" in trecho
    assert "[email protected]" not in trecho


def test_looks_personal_continua_redigindo_cpf() -> None:
    occ = _email(
        "joao.silva@empresa.example CPF 123.456.789-00", value="joao.silva@empresa.example"
    )
    trecho = make_excerpt(occ)

    assert "joao.silva@empresa.example" in trecho
    assert "123.456.789-00" not in trecho


def test_rotulo_e_ate_80_caracteres_antes_do_valor() -> None:
    bloco = "m" * 100 + " Comercial: vendas@empresa.example depois"
    rotulo = make_label(_email(bloco))

    assert rotulo.endswith("Comercial:")
    assert len(rotulo) <= 80
    assert "vendas@" not in rotulo


def test_rotulo_redige_outros_contatos() -> None:
    rotulo = make_label(_email(PARAGRAFO))

    assert "joao.silva" not in rotulo
    assert "123.456.789-00" not in rotulo
    assert "98888" not in rotulo
    assert rotulo.endswith("comercial:")


def test_rotulo_mailto_acrescenta_ancora() -> None:
    occ = Occurrence(
        type=ContactType.EMAIL,
        value="vendas@empresa.example",
        source=EvidenceSourceType.MAILTO,
        order=0,
        block_text="Atendimento: Fale com vendas vendas@empresa.example",
        published="vendas@empresa.example",
        anchor_text="Fale com vendas",
    )

    assert make_label(occ) == "Atendimento: Fale com vendas Fale com vendas"


def test_rotulo_mailto_ancora_igual_ao_valor_nao_repete() -> None:
    occ = Occurrence(
        type=ContactType.EMAIL,
        value="vendas@empresa.example",
        source=EvidenceSourceType.MAILTO,
        order=0,
        block_text="Vendas: vendas@empresa.example",
        published="vendas@empresa.example",
        anchor_text="vendas@empresa.example",
    )

    assert make_label(occ) == "Vendas:"


def test_rotulo_structured_data_vazio() -> None:
    occ = Occurrence(
        type=ContactType.EMAIL,
        value="vendas@empresa.example",
        source=EvidenceSourceType.STRUCTURED_DATA,
        order=0,
        structured_type="Organization",
    )

    assert make_label(occ) == ""


def test_rotulo_d1_ate_o_texto_publicado() -> None:
    publicado = "vendas [at] empresa [dot] example"
    occ = _email(f"Comercial: {publicado} fim", published=publicado, deobfuscated=True)

    assert make_label(occ) == "Comercial:"


def test_structured_data_redige_e_mail_e_telefone_vizinhos_no_tipo_e_no_hint() -> None:
    occ = Occurrence(
        type=ContactType.EMAIL,
        value="vendas@empresa.example",
        source=EvidenceSourceType.STRUCTURED_DATA,
        order=0,
        structured_type="Organization",
        structured_hint="fale com ana@outra.example ou 11 98765-4321 cpf 123.456.789-00",
    )

    trecho = make_excerpt(occ)

    assert "ana@outra.example" not in trecho
    assert "98765" not in trecho
    assert "123.456.789" not in trecho
    assert REDACTED in trecho
    assert trecho.endswith(": vendas@empresa.example")


def test_valor_que_e_sufixo_de_outro_nao_vaza_o_outro() -> None:
    bloco = "RH: maria.rh@empresa.example ou rh@empresa.example"
    occ = _email(bloco, value="rh@empresa.example")

    trecho = make_excerpt(occ)
    rotulo = make_label(occ)

    assert "maria" not in trecho
    assert "maria" not in rotulo
    assert "rh@empresa.example" in trecho
    assert REDACTED in trecho


def test_valor_que_e_sufixo_de_outro_com_o_outro_depois() -> None:
    bloco = "rh@empresa.example ou maria.rh@empresa.example"
    occ = _email(bloco, value="rh@empresa.example")

    assert "maria" not in make_excerpt(occ)
    assert "maria" not in make_label(occ)


def test_sem_ocorrencia_exata_cai_no_caminho_da_ancora() -> None:
    occ = _email("só maria.rh@empresa.example aqui", value="rh@empresa.example")

    assert "maria" not in make_excerpt(occ)
    assert "maria" not in make_label(occ)


def test_controles_bidi_saem_do_trecho_e_do_rotulo() -> None:
    bloco = (
        "Contato \u202emoc\u202c \u2066ab\u2069 \u202a\u202b\u202d\u2067\u2068 "
        "vendas@empresa.example"
    )
    occ = _email(bloco)

    for texto in (make_excerpt(occ), make_label(occ)):
        assert not any(c in texto for c in "\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")


def test_surrogate_solto_no_bloco_ou_no_rotulo_estruturado_encoda() -> None:
    bloco = "Fale \ud800 com vendas@empresa.example \udfff"
    occ = _email(bloco)
    estruturado = Occurrence(
        type=ContactType.EMAIL,
        value="vendas@empresa.example",
        source=EvidenceSourceType.STRUCTURED_DATA,
        order=0,
        structured_type="Org\ud800",
        structured_hint="V\udfffendas",
    )

    for texto in (make_excerpt(occ), make_label(occ), make_excerpt(estruturado)):
        texto.encode("utf-8")
